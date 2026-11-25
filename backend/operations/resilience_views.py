"""Platform-superuser-only sanitized resilience status.

The VPS collector writes a root-owned, group-readable 0640 summary under
a protected /run directory. This endpoint cannot execute system commands,
run backups, read secret keys, or disclose global infrastructure to tenants.
"""
import json
import os
import stat
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

SUMMARY = Path("/run/icommand360-resilience/summary.json")
ALLOWED_OVERALL = {"healthy", "attention", "critical"}
ALLOWED_STATE = {
    "healthy", "attention", "critical", "warning", "stale", "offline",
    "failed", "unknown", "not_configured", "remote_copy_checked", "not_verified",
}
SUMMARY_FIELDS = {
    "generated_at", "overall", "local_backup", "malware_scanner",
    "offsite_backup", "storage", "real_client_evidence_uploads", "alerts",
}
ALERT_CODES = {
    "LOCAL_BACKUP_ATTENTION", "EVIDENCE_SCANNER_ATTENTION",
    "VPS_DISK_CAPACITY", "OFFSITE_RECOVERY_NOT_CERTIFIED",
}
ALERT_FIELDS = {"code", "severity", "title", "action"}
ALLOWED_SUBFIELDS = {
    "local_backup": {"state", "hours_since_snapshot", "verified_restore", "schedule_active"},
    "malware_scanner": {"state", "signature_hours_old", "self_test_hours_ago", "self_test_passed", "schedule_active"},
    "offsite_backup": {"state", "independent_recovery_certified"},
    "storage": {"state", "used_percent", "free_gb"},
}


def safe_summary():
    source = Path(getattr(settings, "IC_RESILIENCE_SUMMARY_FILE", SUMMARY))
    if source.parent.is_symlink():
        return None
    try:
        parent = source.parent.stat()
        if (parent.st_uid != 0 or not stat.S_ISDIR(parent.st_mode)
                or stat.S_IMODE(parent.st_mode) != 0o750):
            return None
        file_descriptor = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            info = os.fstat(file_descriptor)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0
                    or stat.S_IMODE(info.st_mode) != 0o640
                    or info.st_size > 4096):
                return None
            with os.fdopen(file_descriptor, "r", encoding="utf-8") as stream:
                file_descriptor = -1
                content = json.load(stream)
        finally:
            if file_descriptor >= 0:
                os.close(file_descriptor)
        if not isinstance(content, dict) or content.get("schema_version") != 1:
            return None
        if not SUMMARY_FIELDS.issubset(content):
            return None
        generated = datetime.fromisoformat(content["generated_at"].replace("Z", "+00:00"))
        if generated.tzinfo is None:
            return None
        seconds = (datetime.now(timezone.utc) - generated.astimezone(timezone.utc)).total_seconds()
        if seconds < -300 or seconds > 25 * 60:
            return None
        if content["overall"] not in ALLOWED_OVERALL:
            return None
        for name in ("local_backup", "malware_scanner", "offsite_backup", "storage"):
            if not isinstance(content[name], dict):
                return None
            if content[name].get("state") not in ALLOWED_STATE:
                return None
        if content["real_client_evidence_uploads"] != "approval_required":
            # Never display a potentially forged claim that sensitive uploads
            # are enabled: the system of record is an independent release gate.
            return None
        warnings = content.get("alerts")
        if (not isinstance(warnings, list) or len(warnings) > 4
                or any(
                    not isinstance(item, dict)
                    or item.get("code") not in ALERT_CODES
                    or item.get("severity") not in {"critical", "warning"}
                    or any(not isinstance(item.get(key), str)
                           or len(item[key]) > 350
                           for key in ALERT_FIELDS)
                    for item in warnings
                )):
            return None
        # Explicitly project every object: arbitrary nested file/path/credential
        # fields from malformed status reports are never reflected to clients.
        clean = {
            "generated_at": content["generated_at"],
            "overall": content["overall"],
            "real_client_evidence_uploads": content["real_client_evidence_uploads"],
        }
        # Alert text is predefined in the collector, but never reflect
        # unexpected fields even if a corrupted protected file contains them.
        clean["alerts"] = [
            {key: item[key] for key in ALERT_FIELDS} for item in warnings
        ]
        for name, allowed in ALLOWED_SUBFIELDS.items():
            clean[name] = {
                key: content[name].get(key)
                for key in allowed
            }
        return clean
    except (OSError, ValueError, TypeError, KeyError, UnicodeError):
        return None


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def resilience(request):
    if not request.user.is_active or not request.user.is_superuser:
        raise PermissionDenied("Only a platform administrator may view infrastructure health.")
    summary = safe_summary()
    if summary is None:
        response = Response({
            "detail": "Resilience monitor is unavailable or its latest check is stale."
        }, status=503)
    else:
        response = Response(summary)
    response["Cache-Control"] = "no-store, max-age=0"
    return response
