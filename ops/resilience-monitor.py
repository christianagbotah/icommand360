#!/usr/bin/env python3
"""iCommand360 platform resilience attestation; trusted root-only execution.

Produces a sanitized root-owned/group-readable status summary for the Django
platform SUPERUSER interface. No passwords, file paths, raw systemd logs,
snapshot IDs, tenant records, or sensitive evidence metadata leave this file.
"""
import grp
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path("/home/lightworld/backups/icommand360")
LOCAL_PROOF = ROOT / "verified-local-snapshot.json"
REMOTE_PROOF = ROOT / "verified-offsite-snapshot.json"
REMOTE_CONFIG = Path("/etc/icommand360/offsite.json")
STATUS_DIR = Path("/run/icommand360-resilience")
STATUS_FILE = STATUS_DIR / "summary.json"
SIGNATURES = Path("/var/lib/clamav")
BACKUP_TIMER = "icommand360-evidence-backup.timer"
BACKUP_SERVICE = "icommand360-evidence-backup.service"
SCANNER_SERVICE = "icommand360-clamd.service"
SCANNER_MONITOR = "icommand360-scanner-health.service"
SCANNER_TIMER = "icommand360-scanner-health.timer"
SIGNATURE_TIMER = "icommand360-clam-signatures.timer"
OFFSITE_TIMER = "icommand360-offsite-evidence.timer"
SCHEMA = 1


def age_hours(now, timestamp):
    if not timestamp:
        return None
    try:
        # Restic may emit RFC3339 nanoseconds; Python 3.9's datetime
        # parser accepts microseconds, so truncate excess fractional digits.
        normalized = re.sub(r"(\.\d{6})\d+(?=[+-]\d{2}:\d{2}|Z|$)", r"\1", timestamp)
        then = datetime.fromisoformat(normalized.replace("Z", "+00:00"))
        if then.tzinfo is None:
            return None
        age = (now - then.astimezone(timezone.utc)).total_seconds() / 3600
        if age < -0.1:
            return None
        return round(max(age, 0), 1)
    except (AttributeError, TypeError, ValueError):
        return None


def private_receipt(path):
    try:
        if path.is_symlink():
            return None
        data = path.stat()
        if (not stat.S_ISREG(data.st_mode) or data.st_uid != 0
                or stat.S_IMODE(data.st_mode) != 0o600):
            return None
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else None
    except (OSError, ValueError, UnicodeError):
        return None


def systemd_properties(unit, *names):
    try:
        command = ["/usr/bin/systemctl", "show", unit]
        for name in names:
            command.extend(["-p", name])
        result = subprocess.run(
            command, capture_output=True, text=True, check=False,
            timeout=6,
        )
        if result.returncode != 0:
            return {}
        props = {}
        for line in result.stdout.splitlines():
            key, sep, value = line.partition("=")
            if sep and key in names:
                props[key] = value
        return props
    except (OSError, subprocess.TimeoutExpired):
        return {}


def systemd_ok(unit, *, timer=False):
    props = systemd_properties(
        unit, "ActiveState", "UnitFileState", "Result", "ExecMainStatus",
    )
    if timer:
        return props.get("ActiveState") == "active" and props.get("UnitFileState") == "enabled"
    return (props.get("Result") == "success"
            and props.get("ExecMainStatus") == "0")


def backup_health(now):
    data = private_receipt(LOCAL_PROOF)
    age = age_hours(now, data.get("snapshot_time")) if data else None
    receipt_valid = (
        bool(data) and data.get("schema_version") == 1
        and data.get("tag") == "icommand360-incident-vault"
        and isinstance(data.get("snapshot_id"), str)
        and len(data["snapshot_id"]) == 64
    )
    timer_running = systemd_ok(BACKUP_TIMER, timer=True)
    service_ok = systemd_ok(BACKUP_SERVICE)
    status = (
        "healthy" if receipt_valid and age is not None and age <= 30
        and timer_running and service_ok
        else "failed" if not service_ok
        else "stale" if age is None or age > 30
        else "attention"
    )
    return {
        "state": status,
        "hours_since_snapshot": age if receipt_valid else None,
        "verified_restore": bool(receipt_valid and service_ok),
        "schedule_active": timer_running,
    }


def systemd_wallclock_age(now, value):
    # systemctl's ExecMainExitTimestamp prints a weekday and timezone name;
    # never accept timezone-less or unknown timestamps as fresh.
    if not isinstance(value, str):
        return None
    pattern = r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun) (\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2}) (UTC|GMT|EST|EDT)"
    match = re.fullmatch(pattern, value.strip())
    if not match:
        return None
    offset = {"UTC": 0, "GMT": 0, "EST": -5, "EDT": -4}[match.group(3)]
    try:
        date = datetime.fromisoformat(match.group(1) + "T" + match.group(2))
        instant = date.replace(tzinfo=timezone(timedelta(hours=offset)))
        return age_hours(now, instant.isoformat())
    except ValueError:
        return None


def scanner_health(now):
    service = systemd_properties(SCANNER_SERVICE, "ActiveState", "Result")
    healthy_daemon = service.get("ActiveState") == "active" and service.get("Result") == "success"
    check = systemd_properties(SCANNER_MONITOR, "Result", "ExecMainStatus", "ExecMainExitTimestamp")
    checked_age = systemd_wallclock_age(now, check.get("ExecMainExitTimestamp"))
    check_healthy = (check.get("Result") == "success" and check.get("ExecMainStatus") == "0"
                     and checked_age is not None and checked_age <= 2.5)
    signature_age = None
    try:
        files = [SIGNATURES / "daily.cvd", SIGNATURES / "daily.cld"]
        available = [
            item.stat().st_mtime for item in files
            if item.is_file() and not item.is_symlink()
            and item.stat().st_size >= 65536
        ]
        if available:
            signature_age = age_hours(
                now, datetime.fromtimestamp(max(available), timezone.utc).isoformat()
            )
    except OSError:
        pass
    timer_active = systemd_ok(SCANNER_TIMER, timer=True) and systemd_ok(SIGNATURE_TIMER, timer=True)
    status = (
        "healthy" if healthy_daemon and check_healthy and timer_active
        and signature_age is not None and signature_age <= 72
        else "offline" if not healthy_daemon
        else "attention"
    )
    return {
        "state": status,
        "signature_hours_old": signature_age,
        "self_test_hours_ago": checked_age,
        "schedule_active": timer_active,
        "self_test_passed": check_healthy,
    }


def offsite_health():
    if not REMOTE_CONFIG.is_file():
        return {"state": "not_configured", "independent_recovery_certified": False}
    receipt = private_receipt(REMOTE_PROOF)
    if receipt and receipt.get("restored_database_and_all_evidence_sha256") is True:
        # The original VPS cannot prove physical separation by setting a bit.
        return {"state": "remote_copy_checked", "independent_recovery_certified": False}
    return {"state": "not_verified", "independent_recovery_certified": False}


def disk_health():
    try:
        usage = shutil.disk_usage("/")
        used = round((usage.used / usage.total) * 100)
        free_gb = round(usage.free / (1024 ** 3), 1)
    except (OSError, ZeroDivisionError):
        return {"state": "unknown", "used_percent": None, "free_gb": None}
    status = "critical" if used >= 95 else "warning" if used >= 85 else "healthy"
    return {"state": status, "used_percent": used, "free_gb": free_gb}


def action_alerts(local, scanner, offsite, storage):
    """Bounded non-sensitive alerts with fixed remediation wording.

    All strings are trusted constants. Neither filesystem paths nor
    tenant/customer metadata, credentials or systemd log lines are copied.
    """
    alerts = []
    if local["state"] != "healthy":
        alerts.append({
            "code": "LOCAL_BACKUP_ATTENTION",
            "severity": "critical",
            "title": "Local backup requires verification",
            "action": "Check the daily backup service result and complete a protected restore integrity test.",
        })
    if scanner["state"] != "healthy":
        alerts.append({
            "code": "EVIDENCE_SCANNER_ATTENTION",
            "severity": "critical",
            "title": "Malware scanning is not verified",
            "action": "Keep evidence quarantined. Check the private scanner, signature freshness and in-memory self-test.",
        })
    if storage["state"] in ("warning", "critical", "unknown"):
        alerts.append({
            "code": "VPS_DISK_CAPACITY",
            "severity": "critical" if storage["state"] == "critical" else "warning",
            "title": "VPS capacity needs attention",
            "action": "Review disk usage. Preserve encrypted backups, evidence, legal holds and other applications; remove only identified regenerable build caches.",
        })
    if offsite["state"] != "certified" or not offsite["independent_recovery_certified"]:
        alerts.append({
            "code": "OFFSITE_RECOVERY_NOT_CERTIFIED",
            "severity": "warning",
            "title": "Independent disaster recovery not certified",
            "action": "Approve a separate off-VPS destination and escrow the key, then perform a full restore on another authorized machine.",
        })
    return alerts


def collect(now=None):
    now = now or datetime.now(timezone.utc)
    local = backup_health(now)
    scanner = scanner_health(now)
    offsite = offsite_health()
    storage = disk_health()
    critical = (
        local["state"] in {"failed", "stale"}
        or scanner["state"] in {"offline", "attention"}
        or storage["state"] == "critical"
    )
    result = {
        "schema_version": SCHEMA,
        "generated_at": now.isoformat(),
        "overall": "critical" if critical else "attention" if (
            offsite["state"] != "certified" or storage["state"] == "warning"
            or local["state"] != "healthy" or scanner["state"] != "healthy"
        ) else "healthy",
        "local_backup": local,
        "malware_scanner": scanner,
        "offsite_backup": offsite,
        "storage": storage,
        "real_client_evidence_uploads": "approval_required",
        "alerts": action_alerts(local, scanner, offsite, storage),
    }
    return result


def write_report(report):
    if os.geteuid() != 0:
        raise PermissionError("Protected resilience collector requires root.")
    gid = grp.getgrnam("lightworld").gr_gid
    if not STATUS_DIR.exists():
        STATUS_DIR.mkdir(mode=0o750)
    if STATUS_DIR.is_symlink() or not STATUS_DIR.is_dir():
        raise PermissionError("Untrusted monitoring directory.")
    os.chown(STATUS_DIR, 0, gid)
    STATUS_DIR.chmod(0o750)
    descriptor, staging = tempfile.mkstemp(prefix=".resilience-", dir=STATUS_DIR)
    try:
        with os.fdopen(descriptor, "w") as stream:
            os.fchown(stream.fileno(), 0, gid)
            os.fchmod(stream.fileno(), 0o640)
            json.dump(report, stream, sort_keys=True, separators=(",", ":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(staging, STATUS_FILE)
    finally:
        if os.path.exists(staging):
            os.unlink(staging)


if __name__ == "__main__":
    try:
        result = collect()
        write_report(result)
        print(
            "RESILIENCE_MONITOR state=" + result["overall"]
            + " local_backup=" + result["local_backup"]["state"]
            + " scanner=" + result["malware_scanner"]["state"]
            + " offsite=" + result["offsite_backup"]["state"]
            + " disk=" + result["storage"]["state"]
        )
    except (OSError, ValueError, PermissionError, subprocess.SubprocessError):
        print("RESILIENCE_MONITOR_FAILED", file=sys.stderr)
        sys.exit(1)
