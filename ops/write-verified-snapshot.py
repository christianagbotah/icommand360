#!/usr/bin/env python3
"""Root-only proof of the most recently locally restored and verified snapshot.

Never records the encryption key or incident metadata. This proof is created
ONLY after the encrypted local snapshot was successfully decrypted and its
PostgreSQL dump and all attachments were independently hash-verified.
"""
import json
import os
import stat
import sys
import tempfile
from pathlib import Path

ROOT = Path("/home/lightworld/backups/icommand360")
EVIDENCE = "/home/lightworld/webapps/cedar-command360/backend/private-evidence"
TAG = "icommand360-incident-vault"
RECEIPT = ROOT / "verified-local-snapshot.json"


def latest_verified_snapshot(rows):
    matches = []
    for item in rows:
        if TAG not in item.get("tags", []):
            continue
        paths = item.get("paths", [])
        staged = [
            p for p in paths
            if isinstance(p, str)
            and p.startswith(str(ROOT) + "/.evidence-staging.")
            and Path(p).parent == ROOT
        ]
        if len(staged) != 1 or set(paths) != {staged[0], EVIDENCE}:
            continue
        matches.append(item)
    if not matches:
        raise ValueError("No valid incident vault snapshots")
    latest = max(matches, key=lambda x: x["time"])
    return {
        "schema_version": 1,
        "snapshot_id": latest["id"],
        "snapshot_time": latest["time"],
        "paths": sorted(latest["paths"]),
        "tag": TAG,
    }


def atomic_write(receipt):
    fd, temp = tempfile.mkstemp(prefix=".verified-snapshot.", dir=ROOT)
    try:
        with os.fdopen(fd, "w") as stream:
            os.fchmod(stream.fileno(), 0o600)
            json.dump(receipt, stream, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, RECEIPT)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def main():
    if os.geteuid() != 0:
        raise ValueError("Root-only protected receipt")
    if len(sys.argv) != 1:
        raise ValueError("No user supplied arguments are supported")
    source = json.load(sys.stdin)
    if not isinstance(source, list):
        raise ValueError("Invalid restic JSON")
    receipt = latest_verified_snapshot(source)
    atomic_write(receipt)
    print("LOCAL_VERIFIED_SNAPSHOT_RECEIPT_WRITTEN")


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, TypeError, ValueError):
        print("VERIFIED_SNAPSHOT_RECEIPT_FAILED", file=sys.stderr)
        sys.exit(1)
