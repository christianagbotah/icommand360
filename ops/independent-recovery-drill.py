#!/usr/bin/env python3
"""Independent-host recovery drill for iCommand360 encrypted incident evidence.

Runs ONLY on a separately authorized Linux recovery machine. Downloads one
explicitly selected off-VPS snapshot, checks its encrypted repository/index,
restores it to a protected temporary directory, validates the PostgreSQL
custom dump and every attachment against the encrypted custody inventory,
and securely removes plaintext after the check.

No database connection, production overwrite, uploads, pruning, or key
generation occurs. A local backup directory is NEVER an accepted CLI target.
"""
import argparse
import ipaddress
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

SNAPSHOT_TAG = "icommand360-incident-vault"
STAGING_PARENT = "/home/lightworld/backups/icommand360"
EVIDENCE_PATH = "/home/lightworld/webapps/cedar-command360/backend/private-evidence"
VERIFIER = Path(__file__).resolve().parent / "verify-evidence-snapshot.py"
PROVIDERS = {"sftp", "rest", "s3", "b2", "gs", "azure"}
SNAPSHOT_RE = re.compile(r"[a-f0-9]{64}\Z")
SAFE_SSH_PATH = re.compile(r"/[a-zA-Z0-9_./-]+\Z")


class RecoveryError(Exception):
    pass


def protected_file(path):
    target = Path(path)
    if (not target.is_absolute() or target.is_symlink()
            or not target.is_file()):
        raise RecoveryError("A required protected recovery file is missing or unsafe")
    info = target.stat()
    if info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o600:
        raise RecoveryError("Recovery credential must be root-owned, mode 0600")
    return target


def protected_scratch(path):
    target = Path(path)
    if (not target.is_absolute() or target.is_symlink()
            or not target.is_dir()):
        raise RecoveryError("Create a private absolute recovery scratch directory")
    info = target.stat()
    if info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o700:
        raise RecoveryError("Recovery scratch directory must be root-owned, mode 0700")
    # Recovered sensitive files must never enter a deployed app or public
    # webroot, including on a cloned machine.
    if target.as_posix().startswith("/home/lightworld/webapps/"):
        raise RecoveryError("Recovery scratch must be outside application deployment directories")
    if shutil.disk_usage(target).free < 4 * 1024**3:
        raise RecoveryError("Insufficient free space for a protected recovery test")
    return target


def validate_repo(repository):
    if not isinstance(repository, str) or len(repository) > 650 or len(repository) < 2:
        raise RecoveryError("An explicitly approved independent repository is required")
    if re.search(r"[\x00-\x20\x7f]", repository):
        raise RecoveryError("Invalid repository syntax")
    provider = repository.split(":", 1)[0].lower()
    if provider not in PROVIDERS:
        raise RecoveryError("Only an approved remote encrypted repository is allowed")
    if provider in {"rest", "s3"}:
        parsed = urlsplit(repository.split(":", 1)[1])
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username
                or parsed.password or parsed.query or parsed.fragment):
            raise RecoveryError("Remote HTTP provider requires TLS and no embedded credentials")
        host = parsed.hostname.rstrip(".").lower()
        if host in {"localhost", "localhost.localdomain", socket.gethostname().lower()}:
            raise RecoveryError("Loopback/same-machine repository is forbidden")
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            if address.is_loopback or address.is_link_local or address.is_unspecified:
                raise RecoveryError("Loopback/link-local repository is forbidden")
    elif provider == "sftp":
        parsed = re.fullmatch(
            r"sftp:(?:[a-zA-Z0-9_.-]+@)?([a-zA-Z0-9_.-]+):(/[^\s]*)", repository
        )
        if parsed is None:
            raise RecoveryError("Explicit remote SFTP user/host/path is required")
        host = parsed.group(1).lower().rstrip(".")
        if host in {"localhost", "localhost.localdomain", socket.gethostname().lower()}:
            raise RecoveryError("Same-machine SFTP repository is forbidden")
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            if address.is_loopback or address.is_link_local or address.is_unspecified:
                raise RecoveryError("Loopback/link-local SFTP repository is forbidden")
    elif not repository.split(":", 1)[1].strip("/"):
        raise RecoveryError("Remote provider repository identifier is empty")
    return provider


def expected_snapshot_paths(paths):
    if not isinstance(paths, list) or len(paths) != 2 or EVIDENCE_PATH not in paths:
        raise RecoveryError("Snapshot does not contain the required evidence vault")
    candidate = [
        path for path in paths
        if isinstance(path, str)
        and path.startswith(STAGING_PARENT + "/.evidence-staging.")
        and Path(path).parent.as_posix() == STAGING_PARENT
        and re.fullmatch(r"\.evidence-staging\.[a-zA-Z0-9]+", Path(path).name)
    ]
    if len(candidate) != 1 or set(paths) != {candidate[0], EVIDENCE_PATH}:
        raise RecoveryError("Snapshot contains unexpected paths or unsafe staging location")
    return candidate[0]


def require_different_recovery_host(snapshot):
    """Guard against declaring recovery 'independent' on the backup origin."""
    source = snapshot.get("hostname")
    if not isinstance(source, str) or not source.strip():
        raise RecoveryError("Snapshot lacks an identifiable source host")
    origin = source.lower().rstrip(".")
    current = socket.gethostname().lower().rstrip(".")
    fqdn = socket.getfqdn().lower().rstrip(".")
    if (origin in {current, fqdn}
            or (origin.split(".")[0] in {current.split(".")[0], fqdn.split(".")[0]})):
        raise RecoveryError("The origin VPS cannot attest to an independent-host recovery")
    return origin


def sftp_options(provider, identity, hosts):
    if provider != "sftp":
        if identity or hosts:
            raise RecoveryError("SFTP keys are only valid with SFTP repositories")
        return []
    if not identity or not hosts:
        raise RecoveryError("SFTP recovery requires a separate pinned host key and identity")
    for target in (identity, hosts):
        if not SAFE_SSH_PATH.fullmatch(str(target)):
            raise RecoveryError("Unsafe SSH identity or host-key file path")
        protected_file(target)
    if not Path(hosts).read_text().strip():
        raise RecoveryError("Pinned SSH host-key file is empty")
    command = (
        "sftp.command=ssh -i " + str(identity)
        + " -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes"
        + " -o UserKnownHostsFile=" + str(hosts)
        + " -o BatchMode=yes"
    )
    return ["-o", command]


def secure_environment():
    # Provider-specific short-lived credentials may be inherited from the
    # operator's secure environment, but restic password/repository overrides
    # must never alter the explicitly provided recovery target.
    return {key: val for key, val in os.environ.items() if not key.startswith("RESTIC_")}


def restic(repository, password, options, args, timeout=900):
    command = [
        "/usr/bin/restic", "--repo", repository, "--password-file",
        str(password), *options, *args,
    ]
    result = subprocess.run(
        command, env=secure_environment(), capture_output=True,
        check=False, timeout=timeout,
    )
    if result.returncode != 0:
        raise RecoveryError("Encrypted remote recovery operation failed")
    return result.stdout


def select_snapshot(rows, snapshot_id):
    if not isinstance(rows, list):
        raise RecoveryError("Invalid encrypted repository snapshot metadata")
    matches = [
        item for item in rows
        if item.get("id") == snapshot_id
        and SNAPSHOT_TAG in item.get("tags", [])
    ]
    if len(matches) != 1:
        raise RecoveryError("Requested snapshot ID was not found with the incident-vault tag")
    selected = matches[0]
    stage = expected_snapshot_paths(selected.get("paths"))
    return selected, stage


def verify_restore(root, staging):
    path = Path(root)
    if not VERIFIER.is_file() or VERIFIER.is_symlink():
        raise RecoveryError("Read-only integrity verifier must accompany the recovery program")
    manifest = path / staging.lstrip("/") / "manifest.json"
    database = path / staging.lstrip("/") / "database.dump"
    vault = path / EVIDENCE_PATH.lstrip("/")
    # Never permit an encrypted snapshot's symlink to redirect a verifier
    # outside the protected temporary restore root.
    resolved_root = path.resolve(strict=True)
    for location in (manifest, database, vault):
        if location.is_symlink() or not location.resolve(strict=True).is_relative_to(resolved_root):
            raise RecoveryError("Snapshot contains unsafe restored file paths")
    command = [
        sys.executable, str(VERIFIER), "verify",
        str(manifest), str(database), str(vault),
    ]
    checked = subprocess.run(
        command, capture_output=True, check=False, timeout=600,
    )
    if checked.returncode != 0 or b"RESTORE_VERIFIED " not in checked.stdout:
        raise RecoveryError("PostgreSQL archive or evidence SHA-256 verification failed")
    return json.loads(manifest.read_text())


def write_drill_report(path, report):
    if path is None:
        return
    target = Path(path)
    parent = target.parent
    if target.exists() or target.is_symlink() or not parent.is_dir():
        raise RecoveryError("Independent recovery report path must not already exist")
    if parent.stat().st_uid != 0 or stat.S_IMODE(parent.stat().st_mode) != 0o700:
        raise RecoveryError("Recovery report directory must be root-owned, mode 0700")
    with target.open("x") as output:
        os.fchmod(output.fileno(), 0o600)
        json.dump(report, output, sort_keys=True)
        output.write("\n")
        output.flush()
        os.fsync(output.fileno())


def run_drill(repository, password, snapshot_id, scratch, identity=None,
              hosts=None, report_file=None):
    if os.geteuid() != 0:
        raise RecoveryError("Independent recovery must run as root on an authorized machine")
    if not SNAPSHOT_RE.fullmatch(snapshot_id):
        raise RecoveryError("A full 64-character approved snapshot ID is required")
    provider = validate_repo(repository)
    protected_file(password)
    protected_scratch(scratch)
    opts = sftp_options(provider, identity, hosts)
    if not shutil.which("pg_restore"):
        raise RecoveryError("PostgreSQL client tools are required for database archive verification")
    if not VERIFIER.is_file() or VERIFIER.is_symlink():
        raise RecoveryError("Evidence integrity verifier is missing")
    rows = json.loads(restic(repository, password, opts, [
        "snapshots", "--json", "--tag", SNAPSHOT_TAG
    ], timeout=180))
    selected, staging = select_snapshot(rows, snapshot_id)
    source_hostname = require_different_recovery_host(selected)
    restic(repository, password, opts, ["check", "--quiet"], timeout=1800)
    with tempfile.TemporaryDirectory(prefix=".icommand360-recovery-", dir=scratch) as temp:
        # The restored plaintext never enters the production app, database,
        # webroot, or user-supplied permanent destination.
        restic(repository, password, opts, [
            "restore", snapshot_id, "--target", temp, "--quiet",
        ], timeout=3600)
        inventory = verify_restore(temp, staging)
        # pg_restore --list only inspects the table of contents. Separately
        # decompress and stream the ENTIRE archive to /dev/null; this reads
        # the backup's contents without creating a database or SQL files.
        database = Path(temp) / staging.lstrip("/") / "database.dump"
        archive_check = subprocess.run(
            [shutil.which("pg_restore"), "--file=/dev/null", str(database)],
            capture_output=True, check=False, timeout=900,
        )
        if archive_check.returncode != 0:
            raise RecoveryError("Full PostgreSQL archive decompression failed")
        report = {
            "schema_version": 1,
            "snapshot_id": snapshot_id,
            "snapshot_time": selected["time"],
            "verified_at": datetime.now(timezone.utc).isoformat(),
            "recovery_host": socket.gethostname(),
            "source_backup_host": source_hostname,
            "provider_type": provider,
            "evidence_file_count": inventory["file_count"],
            "evidence_file_bytes": inventory["file_bytes"],
            "database_and_evidence_sha256_verified": True,
            "production_database_modified": False,
            "plaintext_removed_after_verification": True,
            "automated_offsite_replication_approved": False,
        }
    write_drill_report(report_file, report)
    print(
        "INDEPENDENT_RECOVERY_DRILL_PASS"
        " evidence_files=" + str(report["evidence_file_count"])
        + " evidence_bytes=" + str(report["evidence_file_bytes"])
        + " database_sha256=match evidence_sha256=match"
    )
    print("PRODUCTION_DATABASE_UNCHANGED=1 PLAINTEXT_RESTORE_CLEANED=1")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--password-file", required=True)
    parser.add_argument("--snapshot-id", required=True)
    parser.add_argument("--scratch-dir", required=True)
    parser.add_argument("--sftp-ssh-key")
    parser.add_argument("--sftp-known-hosts")
    parser.add_argument("--report-file")
    options = parser.parse_args()
    run_drill(
        options.repository, Path(options.password_file), options.snapshot_id,
        Path(options.scratch_dir), options.sftp_ssh_key,
        options.sftp_known_hosts, options.report_file,
    )


if __name__ == "__main__":
    try:
        main()
    except (RecoveryError, OSError, ValueError, KeyError, TypeError,
            json.JSONDecodeError, subprocess.SubprocessError) as error:
        print(
            "INDEPENDENT_RECOVERY_DRILL_FAILED " +
            (str(error) if isinstance(error, RecoveryError) else type(error).__name__),
            file=sys.stderr,
        )
        sys.exit(1)
