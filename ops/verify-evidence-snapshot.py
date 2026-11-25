#!/usr/bin/env python3
"""Check encrypted evidence restores without modifying a live database."""
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        while data := stream.read(131072):
            h.update(data)
    return h.hexdigest()


def check_db(path):
    pg_restore = shutil.which("pg_restore")
    if not pg_restore:
        raise ValueError("PostgreSQL archive verification tools are unavailable")
    result = subprocess.run(
        [pg_restore, "--list", str(path)],
        capture_output=True, text=True, timeout=90, check=False,
    )
    if result.returncode != 0 or "operations_incidentevidence" not in result.stdout:
        raise ValueError("Unreadable or incomplete PostgreSQL custom-format dump")


def prepare(audit, database, manifest):
    data = json.loads(audit.read_text())
    if data.get("schema_version") != 1:
        raise ValueError("Unsupported manifest schema")
    check_db(database)
    data["database_dump_sha256"] = digest(database)
    with manifest.open("x") as stream:
        stream.write(json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n")
    manifest.chmod(0o600)
    print(f"MANIFEST_PREPARED files={data['file_count']} bytes={data['file_bytes']}")


def verify(manifest, database, directory):
    data = json.loads(manifest.read_text())
    if data.get("schema_version") != 1 or not isinstance(data.get("records"), list):
        raise ValueError("Malformed custody inventory")
    check_db(database)
    if digest(database) != data.get("database_dump_sha256"):
        raise ValueError("Database dump checksum mismatch")
    root = directory.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("No restored private evidence directory")
    seen = set()
    total = 0
    for item in data["records"]:
        key = item["key"]
        if not isinstance(key, str):
            raise ValueError("Bad evidence path")
        relative = Path(key)
        if not relative.parts or relative.is_absolute() or ".." in relative.parts:
            raise ValueError("Unsafe evidence path")
        if key in seen:
            raise ValueError("Duplicate evidence key")
        seen.add(key)
        file = root / relative
        if file.is_symlink() or not file.is_file() or not file.resolve().is_relative_to(root):
            raise ValueError("Missing or unsafe restored attachment")
        if not stat.S_ISREG(file.lstat().st_mode):
            raise ValueError("Restored attachment is not a regular file")
        if file.stat().st_size != item["bytes"] or digest(file) != item["sha256"]:
            raise ValueError("Restored file fails SHA-256 or size check")
        total += item["bytes"]
    found = set()
    for parent, folders, files in os.walk(root, followlinks=False):
        for name in folders:
            child = Path(parent)/name
            if child.is_symlink() or not child.is_dir():
                raise ValueError("Unsafe restored folder")
        for name in files:
            child = Path(parent)/name
            if child.is_symlink() or not child.is_file():
                raise ValueError("Unsafe restored file")
            found.add(child.relative_to(root).as_posix())
    if found != seen or total != data["file_bytes"] or len(seen) != data["file_count"]:
        raise ValueError("Restored file set does not match evidence inventory")
    print(f"RESTORE_VERIFIED files={len(seen)} bytes={total} database_sha256=match evidence_sha256=match")


if __name__ == "__main__":
    try:
        if len(sys.argv) != 5:
            raise ValueError("Usage: prepare/verify <manifest/audit> <database.dump> <evidence_dir>")
        args = [Path(value) for value in sys.argv[2:]]
        if sys.argv[1] == "prepare":
            prepare(*args)
        elif sys.argv[1] == "verify":
            verify(*args)
        else:
            raise ValueError("Unknown action")
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        print(f"BACKUP_VERIFICATION_FAILED ({type(exc).__name__})", file=sys.stderr)
        sys.exit(1)
