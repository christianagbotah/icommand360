"""Unit tests for opt-in offsite evidence replication.

Never invokes a real remote host, copies private evidence or requires secrets.
"""
import importlib.util
import io
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from ops.test_support import synthetic_root_owned
from unittest.mock import patch


def load(name):
    path = Path(__file__).parent / name
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


offsite = load("offsite-evidence-recovery.py")
receipt = load("write-verified-snapshot.py")
GOOD_STAGE = str(offsite.ROOT / ".evidence-staging.fixture123")
GOOD_PATHS = [offsite.EVIDENCE, GOOD_STAGE]
GOOD_ID = "a" * 64


class OffsitePreflightTests(unittest.TestCase):
    def test_supported_independent_providers(self):
        for dest, typ in [
            ("sftp:backup@separate.example.org:/vault/security", "sftp"),
            ("s3:https://s3.example.org/security-vault", "s3"),
            ("rest:https://vault.example.org/icommand360", "rest"),
            ("b2:example-private:/security", "b2"),
            ("gs:security-vault:/icommand360", "gs"),
            ("azure:example:/security", "azure"),
        ]:
            with self.subTest(dest=typ):
                self.assertEqual(offsite.validate_remote(dest), typ)

    def test_rejects_local_insecure_and_inline_credential_destinations(self):
        for dest in [
            str(offsite.LOCAL_REPO),
            "local:/tmp/backup",
            "file:///mnt/backup",
            "rest:http://example.org/repo",
            "s3:http://example.org/vault",
            "rest:https://user:password@example.org",
            "rest:https://example.org/repo?secret=abc",
            "sftp:backup@127.0.0.1:/vault",
            "sftp:backup@localhost:/vault",
            "sftp:backup@127.0.0.1:relative",
            "sftp:backup@example.org:/vault\ninvalid",
            "s3:https://localhost/vault",
            "",
        ]:
            with self.subTest(destination=dest[:24]):
                with self.assertRaises(offsite.OffsiteError):
                    offsite.validate_remote(dest)

    def test_accepts_only_the_expected_restore_tree(self):
        self.assertEqual(offsite.expected_paths(GOOD_PATHS), GOOD_STAGE)
        for invalid in [
            [],
            [GOOD_STAGE],
            [offsite.EVIDENCE, offsite.EVIDENCE],
            [offsite.EVIDENCE, str(offsite.ROOT / "other")],
            [offsite.EVIDENCE, "/tmp/.evidence-staging.bad"],
            [offsite.EVIDENCE, GOOD_STAGE, "/etc"],
        ]:
            with self.assertRaises(offsite.OffsiteError):
                offsite.expected_paths(invalid)

    def test_records_only_latest_valid_incident_vault(self):
        rows = [
            {"id": "a" * 64, "time": "2026-11-24T08:00:00Z",
             "paths": GOOD_PATHS, "tags": [offsite.TAG]},
            {"id": "b" * 64, "time": "2026-11-24T09:00:00Z",
             "paths": GOOD_PATHS, "tags": [offsite.TAG]},
            {"id": "c" * 64, "time": "2026-11-24T20:00:00Z",
             "paths": ["/not/an/evidence/root"], "tags": [offsite.TAG]},
        ]
        proof = receipt.latest_verified_snapshot(rows)
        self.assertEqual(proof["snapshot_id"], "b" * 64)
        self.assertEqual(proof["paths"], sorted(GOOD_PATHS))

    def test_signed_snapshot_age_and_identity_rejects_stale(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "receipt.json"
            record = {
                "schema_version": 1, "tag": offsite.TAG,
                "paths": GOOD_PATHS, "snapshot_id": GOOD_ID,
                "snapshot_time": datetime.now(timezone.utc).isoformat(),
            }
            target.write_text(json.dumps(record))
            with patch.object(offsite, "RECEIPT", target):
                self.assertEqual(offsite.load_verified_receipt()["snapshot_id"], GOOD_ID)
                record["snapshot_time"] = (
                    datetime.now(timezone.utc) - timedelta(days=4)
                ).isoformat()
                target.write_text(json.dumps(record))
                with self.assertRaises(offsite.OffsiteError):
                    offsite.load_verified_receipt()

    def test_missing_configuration_blocks_transfer_before_any_network(self):
        with tempfile.TemporaryDirectory() as temp:
            missing = Path(temp) / "no-such-offsite-config.json"
            with patch.object(offsite, "REMOTE_CONFIG", missing), patch.object(
                offsite.os, "geteuid", return_value=0
            ):
                with patch("sys.argv", ["offsite", "status"]):
                    with patch("sys.stdout", new_callable=io.StringIO) as out:
                        offsite.main()
                        self.assertIn("NOT_CONFIGURED", out.getvalue())
                with patch("sys.argv", ["offsite", "replicate"]):
                    with self.assertRaises(offsite.OffsiteError):
                        offsite.main()

    def test_sftp_transport_must_use_pinned_host_and_dedicated_key(self):
        policy = offsite._sftp_options("sftp:backup@example.org:/vault")
        self.assertEqual(policy[0], "-o")
        command = policy[1]
        self.assertIn("StrictHostKeyChecking=yes", command)
        self.assertIn("/etc/icommand360/offsite-known-hosts", command)
        self.assertIn("/etc/icommand360/offsite-ssh-key", command)
        self.assertIn("BatchMode=yes", command)
        self.assertEqual(offsite._sftp_options("s3:https://s3.example.org/vault"), [])

    def test_config_files_must_be_root_owned_mode_0600_and_not_links(self):
        with tempfile.TemporaryDirectory() as directory:
            key = Path(directory) / "sample"
            key.write_text("synthetic-test-only-not-a-real-key")
            key.chmod(0o600)
            with synthetic_root_owned(key):
                offsite.protected_regular(key)
                key.chmod(0o644)
                with self.assertRaises(offsite.OffsiteError):
                    offsite.protected_regular(key)
                key.chmod(0o600)
                alias = Path(directory) / "alias"
                alias.symlink_to(key)
                with self.assertRaises(offsite.OffsiteError):
                    offsite.protected_regular(alias)

    def test_destination_snapshot_must_match_exact_verified_source(self):
        record = {"snapshot_id": GOOD_ID, "snapshot_time": "2026-11-24T12:00:00Z",
                  "paths": GOOD_PATHS, "tag": offsite.TAG}
        matching = {
            "id": "b" * 64, "time": record["snapshot_time"],
            "paths": GOOD_PATHS, "tags": [offsite.TAG],
        }
        with patch.object(offsite, "restic", return_value=json.dumps([matching]).encode()):
            self.assertEqual(offsite.copied_snapshot("sftp:ops@example.org:/vault", record),
                             "b" * 64)
        with patch.object(offsite, "restic", return_value=json.dumps([
            {**matching, "paths": ["/unrelated"]}
        ]).encode()):
            with self.assertRaises(offsite.OffsiteError):
                offsite.copied_snapshot("sftp:ops@example.org:/vault", record)


if __name__ == "__main__":
    unittest.main(verbosity=2)
