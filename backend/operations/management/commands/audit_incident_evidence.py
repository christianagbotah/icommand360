"""Read-only, fail-closed inventory of every private incident evidence attachment.

The JSON inventory is sensitive and must be held only in encrypted backups or
a root-owned 0600 staging file. Fail on missing, modified, orphaned or unsafe
evidence before an encrypted backup may be considered successful.
"""
import hashlib
import json
import os
import stat
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from operations.models import IncidentEvidence
from operations.control_room_evidence_storage import verified_open

CHUNK_BYTES = 128 * 1024


def inventory():
    root = Path(settings.IC_EVIDENCE_ROOT).resolve(strict=True)
    info = root.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o077:
        raise ValueError("Evidence directory must be private and accessible only to its owner.")
    items = []
    expected = set()
    seen = set()
    total_bytes = 0
    # A deploy may add nullable custody-review columns before migrations run.
    # The protected pre-migration backup must still work: only load existing
    # content-integrity and custody fields, never the new review metadata.
    rows = (IncidentEvidence.objects.select_related("case", "case__incident")
            .defer("retention_last_reviewed_at", "retention_last_reviewed_by",
                   "retention_last_review_note")
            .order_by("pk"))
    for item in rows.iterator(chunk_size=100):
        if not item.storage_key:
            if item.kind != IncidentEvidence.Kind.CCTV_REFERENCE:
                raise ValueError("File evidence has no storage key.")
            continue
        key = item.storage_key
        relative = Path(key)
        if (relative.is_absolute() or ".." in relative.parts or not relative.parts
                or any(part in ("", ".") for part in relative.parts)):
            raise ValueError("Invalid evidence path.")
        if key in expected:
            raise ValueError("Duplicate evidence storage key.")
        expected.add(key)
        # Verify the full cryptographic digest using the storage's existing
        # no-follow and same-open-descriptor validation rules.
        with verified_open(item):
            pass
        source = root / key
        meta = source.lstat()
        if not stat.S_ISREG(meta.st_mode) or meta.st_mode & 0o077:
            raise ValueError("Evidence file has unsafe permissions or is not regular.")
        total_bytes += item.byte_size
        items.append({
            "id": item.pk,
            "organisation_id": item.case.incident.organisation_id,
            "branch_id": item.case.incident.branch_id,
            "case_id": item.case_id,
            "key": key,
            "bytes": item.byte_size,
            "sha256": item.sha256,
            "legal_hold": item.legal_hold,
            "scan_status": item.scan_status,
            "review_status": item.status,
        })
    for directory, dirs, files in os.walk(root, topdown=True, followlinks=False):
        for name in dirs:
            path = Path(directory) / name
            mode = path.lstat().st_mode
            if not stat.S_ISDIR(mode) or mode & 0o077:
                raise ValueError("Unsafe directory or symbolic link in private evidence store.")
        for name in files:
            path = Path(directory) / name
            mode = path.lstat().st_mode
            if not stat.S_ISREG(mode) or mode & 0o077:
                raise ValueError("Unsafe file or symbolic link in private evidence store.")
            key = path.relative_to(root).as_posix()
            if key in seen:
                raise ValueError("Duplicate private evidence path.")
            seen.add(key)
    if seen != expected:
        raise ValueError(
            f"Evidence inventory is incomplete: {len(expected-seen)} missing and "
            f"{len(seen-expected)} unregistered files."
        )
    return {
        "schema_version": 1,
        "file_count": len(items),
        "file_bytes": total_bytes,
        "records": items,
    }


class Command(BaseCommand):
    help = "Check every evidence file and output a deterministic JSON custody inventory"

    def handle(self, *args, **options):
        try:
            result = inventory()
        except Exception as exc:
            # Do not disclose private storage keys or file content in errors.
            raise CommandError(
                f"Evidence inventory verification failed ({type(exc).__name__}). "
                "Do not mark this backup successful."
            ) from None
        self.stdout.write(json.dumps(result, sort_keys=True, separators=(",", ":")))
