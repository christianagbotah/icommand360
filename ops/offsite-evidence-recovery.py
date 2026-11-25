#!/usr/bin/env python3
"""Off-VPS replication of a verified incident-vault snapshot.

Root-only, opt-in. Copies the local encrypted restic snapshot to a SECOND
encrypted restic repository and downloads/restores it to a protected temp
directory to verify every attachment and PostgreSQL dump checksum.

No offsite configuration means NO NETWORK ACCESS and no transfer.
"""
import ipaddress
import json
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path("/home/lightworld/backups/icommand360")
EVIDENCE = "/home/lightworld/webapps/cedar-command360/backend/private-evidence"
LOCAL_REPO = ROOT / "encrypted-restic"
LOCAL_PASSWORD = Path("/etc/icommand360/evidence-restic.password")
REMOTE_CONFIG = Path("/etc/icommand360/offsite.json")
REMOTE_PASSWORD = Path("/etc/icommand360/offsite-restic.password")
SFTP_KNOWN_HOSTS = Path("/etc/icommand360/offsite-known-hosts")
SFTP_IDENTITY = Path("/etc/icommand360/offsite-ssh-key")
RECEIPT = ROOT / "verified-local-snapshot.json"
RESULT = ROOT / "verified-offsite-snapshot.json"
VERIFIER = Path("/usr/local/libexec/icommand360/verify-evidence-snapshot.py")
TAG = "icommand360-incident-vault"
REMOTE_SCHEMES = {"sftp", "s3", "rest", "b2", "gs", "azure"}


class OffsiteError(Exception):
    pass


def protected_regular(path):
    if path.is_symlink() or not path.is_file():
        raise OffsiteError("Missing protected configuration or encryption key")
    meta = path.stat()
    if meta.st_uid != 0 or stat.S_IMODE(meta.st_mode) != 0o600:
        raise OffsiteError("Backup configuration or password permissions are unsafe")


def validate_remote(repository):
    if not isinstance(repository, str) or not (1 <= len(repository) <= 650):
        raise OffsiteError("An approved remote repository is required")
    if re.search(r"[\x00-\x20\x7f]", repository):
        raise OffsiteError("Invalid remote repository syntax")
    provider = repository.split(":", 1)[0].lower()
    if provider not in REMOTE_SCHEMES:
        raise OffsiteError("Local/insecure backup target refused")
    host = ""
    if provider in ("s3", "rest"):
        url = repository.split(":", 1)[1]
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise OffsiteError("TLS, host identity and credential separation required")
        if parsed.fragment or parsed.query:
            raise OffsiteError("Secrets and query strings are not allowed in backup location")
        host = parsed.hostname
    elif provider == "sftp":
        match = re.fullmatch(r"sftp:(?:[a-zA-Z0-9_.-]+@)?([a-zA-Z0-9_.-]+):(/[^\s]*)", repository)
        if not match:
            raise OffsiteError("Require a valid explicit remote SFTP host and path")
        host = match.group(1)
    else:
        if not repository.split(":", 1)[1].strip("/"):
            raise OffsiteError("A valid cloud repository identifier is required")
    if host:
        hostname = host.lower().rstrip(".")
        if hostname in ("localhost", "localhost.localdomain", socket.gethostname().lower()):
            raise OffsiteError("Same-host destinations are not off-VPS")
        try:
            ip = ipaddress.ip_address(hostname)
            if ip.is_loopback or ip.is_link_local or ip.is_unspecified:
                raise OffsiteError("Loopback/link-local repository target forbidden")
        except ValueError:
            pass
    return provider


def read_config():
    if not REMOTE_CONFIG.exists():
        raise OffsiteError("No authorized remote repository configured")
    protected_regular(REMOTE_CONFIG)
    config = json.loads(REMOTE_CONFIG.read_text())
    if not isinstance(config, dict) or set(config) != {
        "repository", "operator_approval_reference", "independent_key_escrow_reference"
    }:
        raise OffsiteError("Offsite approval metadata is missing")
    provider = validate_remote(config["repository"])
    if provider == "sftp":
        # The service never trusts a first-use host key or agent-provided
        # identity. A separate pinned public host key and dedicated private
        # identity are mandatory for every approved SFTP destination.
        protected_regular(SFTP_KNOWN_HOSTS)
        protected_regular(SFTP_IDENTITY)
        if not SFTP_KNOWN_HOSTS.read_text().strip():
            raise OffsiteError("SFTP host key pinning configuration is empty")
    for key in ("operator_approval_reference", "independent_key_escrow_reference"):
        val = config.get(key)
        if not isinstance(val, str) or not re.fullmatch(r"[a-zA-Z0-9._:/-]{6,128}", val):
            raise OffsiteError("External approval and key escrow receipts are required")
    provider_secrets = Path("/etc/icommand360/offsite-provider.env")
    if provider_secrets.exists():
        protected_regular(provider_secrets)
    protected_regular(LOCAL_PASSWORD)
    protected_regular(REMOTE_PASSWORD)
    if LOCAL_PASSWORD.resolve() == REMOTE_PASSWORD.resolve():
        raise OffsiteError("Separate repository encryption passwords required")
    if LOCAL_PASSWORD.read_bytes() == REMOTE_PASSWORD.read_bytes():
        raise OffsiteError("Local and offsite repositories must use distinct encryption passwords")
    if not (LOCAL_REPO / "config").is_file():
        raise OffsiteError("Local encrypted backup repository missing")
    protected_regular(RECEIPT)
    if not VERIFIER.is_file() or VERIFIER.is_symlink() or VERIFIER.stat().st_uid != 0:
        raise OffsiteError("Protected restore verifier is missing")
    return config, provider


def expected_paths(paths):
    if not isinstance(paths, list) or len(paths) != 2 or EVIDENCE not in paths:
        raise OffsiteError("Unexpected backup paths")
    staging = [
        p for p in paths
        if isinstance(p, str)
        and p.startswith(str(ROOT) + "/.evidence-staging.")
        and Path(p).parent == ROOT
    ]
    if len(staging) != 1 or set(paths) != {staging[0], EVIDENCE}:
        raise OffsiteError("Unrecognized incident-vault staging directory")
    return staging[0]


def load_verified_receipt():
    receipt = json.loads(RECEIPT.read_text())
    if receipt.get("schema_version") != 1 or receipt.get("tag") != TAG:
        raise OffsiteError("No approved locally verified snapshot")
    expected_paths(receipt.get("paths"))
    try:
        scanned = datetime.fromisoformat(receipt["snapshot_time"].replace("Z", "+00:00"))
    except (KeyError, ValueError, TypeError) as exc:
        raise OffsiteError("Bad locally verified snapshot timestamp") from exc
    age = (datetime.now(timezone.utc) - scanned).total_seconds()
    if age < -300 or age > 36 * 3600:
        raise OffsiteError("Local verified snapshot is stale or in the future")
    if not re.fullmatch("[0-9a-f]{64}", receipt.get("snapshot_id", "")):
        raise OffsiteError("Invalid locally verified snapshot identity")
    return receipt


def sanitized_restic_environment():
    env = {k: v for k, v in os.environ.items() if not k.startswith("RESTIC_")}
    env["RESTIC_CACHE_DIR"] = str(ROOT / ".offsite-restic-cache")
    return env


def _sftp_options(repo):
    if not str(repo).startswith("sftp:"):
        return []
    # restic invokes this trusted SSH command to establish the SFTP session.
    # Never disable strict host-key checking or embed credentials in the URI.
    return [
        "-o", "sftp.command=ssh -i /etc/icommand360/offsite-ssh-key"
              " -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes"
              " -o UserKnownHostsFile=/etc/icommand360/offsite-known-hosts"
              " -o BatchMode=yes"
    ]


def restic(repo, password_file, command, *args, timeout=900):
    argv = [
        "/usr/bin/restic", "--repo", str(repo),
        "--password-file", str(password_file), *_sftp_options(repo),
        *command, *args
    ]
    result = subprocess.run(
        argv, env=sanitized_restic_environment(),
        capture_output=True, timeout=timeout, check=False,
    )
    if result.returncode:
        raise OffsiteError("Encrypted repository operation failed")
    return result.stdout


def source_snapshot_verified(receipt):
    rows = json.loads(restic(LOCAL_REPO, LOCAL_PASSWORD, ["snapshots", "--json", "--tag", TAG]))
    return any(
        r.get("id") == receipt["snapshot_id"]
        and r.get("time") == receipt["snapshot_time"]
        and sorted(r.get("paths", [])) == sorted(receipt["paths"])
        and TAG in r.get("tags", [])
        for r in rows
    )


def copied_snapshot(repository, receipt):
    rows = json.loads(restic(repository, REMOTE_PASSWORD, ["snapshots", "--json", "--tag", TAG]))
    matches = [
        r for r in rows
        if r.get("time") == receipt["snapshot_time"]
        and sorted(r.get("paths", [])) == sorted(receipt["paths"])
        and TAG in r.get("tags", [])
    ]
    if len(matches) != 1:
        raise OffsiteError("Destination snapshot identity or metadata mismatch")
    return matches[0]["id"]


def restore_and_verify(repository, snapshot_id, receipt):
    with tempfile.TemporaryDirectory(prefix=".offsite-recovery-", dir=ROOT) as folder:
        # This restores bytes freshly read from the distinct remote repository,
        # never from the source/local encrypted restic repository.
        restic(repository, REMOTE_PASSWORD,
               ["restore", snapshot_id, "--target", folder, "--quiet"],
               timeout=2400)
        staging = expected_paths(receipt["paths"])
        root = Path(folder)
        args = [
            "/usr/bin/python3", str(VERIFIER), "verify",
            str(root / staging.lstrip("/") / "manifest.json"),
            str(root / staging.lstrip("/") / "database.dump"),
            str(root / EVIDENCE.lstrip("/")),
        ]
        proc = subprocess.run(args, capture_output=True, check=False, timeout=480)
        if proc.returncode != 0:
            raise OffsiteError("Remote-repository decrypted recovery integrity check failed")


def write_receipt(source, target, provider):
    data = {
        "schema_version": 1,
        "source_snapshot_id": source["snapshot_id"],
        "remote_snapshot_id": target,
        "snapshot_time": source["snapshot_time"],
        "verified_at": datetime.now(timezone.utc).isoformat(),
        "provider_type": provider,
        "restored_database_and_all_evidence_sha256": True,
        "independent_host_restore_verified": False,
    }
    fd, temporary = tempfile.mkstemp(prefix=".offsite-proof.", dir=ROOT)
    try:
        with os.fdopen(fd, "w") as output:
            os.fchmod(output.fileno(), 0o600)
            json.dump(data, output, sort_keys=True)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, RESULT)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main():
    if os.geteuid() != 0:
        raise OffsiteError("Offsite evidence replication runs only as the protected root service")
    if len(sys.argv) != 2 or sys.argv[1] not in ("status", "replicate", "verify"):
        raise OffsiteError("Use status, replicate or verify")
    mode = sys.argv[1]
    if not REMOTE_CONFIG.exists():
        print("OFFSITE_STATUS=NOT_CONFIGURED no_remote_transfer_performed=1")
        if mode == "status":
            return
        raise OffsiteError("No approved off-VPS destination; nothing transferred")
    cfg, provider = read_config()
    source = load_verified_receipt()
    if mode != "status" and shutil.disk_usage(ROOT).free < 4 * 1024**3:
        raise OffsiteError("Insufficient free space for a safe recovery drill")
    if not source_snapshot_verified(source):
        raise OffsiteError("Local backup snapshot is not the last successfully restored one")
    if mode == "status":
        print(f"OFFSITE_STATUS=CONFIGURED provider={provider} local_preflight=pass remote_reachability=not_tested")
        return
    repo = cfg["repository"]
    if mode == "replicate":
        # Do not auto-initialize, modify, prune or delete unknown remote repositories.
        restic(repo, REMOTE_PASSWORD, ["snapshots", "--json"], timeout=120)
        subprocess.run(
            [
                "/usr/bin/restic",
                "--repo", repo, "--password-file", str(REMOTE_PASSWORD),
                *_sftp_options(repo),
                "copy", "--from-repo", str(LOCAL_REPO),
                "--from-password-file", str(LOCAL_PASSWORD),
                "--limit-upload", "2048", source["snapshot_id"],
            ],
            env=sanitized_restic_environment(), capture_output=True,
            check=True, timeout=3600,
        )
        print("OFFSITE_ENCRYPTED_SNAPSHOT_COPY_COMPLETED")
    target = copied_snapshot(repo, source)
    restic(repo, REMOTE_PASSWORD, ["check", "--quiet"], timeout=1800)
    restore_and_verify(repo, target, source)
    # No success receipt if the local verified snapshot was superseded while
    # a slow offsite transfer was running.
    if json.loads(RECEIPT.read_text()).get("snapshot_id") != source["snapshot_id"]:
        raise OffsiteError("Local verified snapshot advanced; re-run offsite replication")
    write_receipt(source, target, provider)
    print("OFFSITE_REMOTE_DOWNLOAD_AND_SHA256_RECOVERY_PASS")
    print("INDEPENDENT_HOST_RESTORE=STILL_REQUIRED")


if __name__ == "__main__":
    def interrupted(_signal, _frame):
        raise OffsiteError("Replication interrupted; offsite proof not updated")
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    try:
        main()
    except (OffsiteError, OSError, ValueError, KeyError, TypeError,
            json.JSONDecodeError, subprocess.SubprocessError) as exc:
        # Deliberately do not echo provider URLs, credentials, private paths,
        # restic stderr, or incident names to system logs.
        print("OFFSITE_REPLICATION_BLOCKED: " + (
            str(exc) if isinstance(exc, OffsiteError)
            else type(exc).__name__
        ), file=sys.stderr)
        sys.exit(1)
