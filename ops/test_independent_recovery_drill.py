"""Safety tests for the portable, separate-host incident evidence restore drill.

No real remote endpoints, credentials, uploads, or production DB mutations.
"""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from ops.test_support import synthetic_root_owned
from unittest.mock import patch

HERE = Path(__file__).parent
spec = importlib.util.spec_from_file_location(
    "icommand_independent_recovery", HERE / "independent-recovery-drill.py"
)
recovery = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recovery)

GOOD_ID = "a" * 64
STAGE = recovery.STAGING_PARENT + "/.evidence-staging.fixture123"
GOOD_PATHS = [recovery.EVIDENCE_PATH, STAGE]


class IndependentRecoveryDrillTests(unittest.TestCase):
    def test_accepts_approved_remote_transport_syntax_only(self):
        for source in [
            "sftp:backup@offsite.example.org:/secure/icommand360",
            "s3:https://object.example.org/vault",
            "rest:https://rest.example.org/security",
            "b2:somebucket:/records",
            "gs:securitybucket:/records",
            "azure:securityaccount:/records",
        ]:
            with self.subTest(source=source.split(":")[0]):
                self.assertIn(recovery.validate_repo(source), recovery.PROVIDERS)

    def test_refuses_insecure_same_machine_or_embed_password(self):
        for source in [
            "", "/mnt/backup", "/tmp/repo", "file:/tmp/repo",
            "rest:http://example.org", "s3:http://example.org/backup",
            "rest:https://user:password@example.org",
            "rest:https://example.org/vault?token=private",
            "sftp:ops@localhost:/backup", "sftp:ops@127.0.0.1:/backup",
            "s3:https://127.0.0.1/backup", "sftp:ops@example.org:relative",
            "sftp:ops@example.org:/backup\nmalicious",
        ]:
            with self.subTest(source=source[:22]):
                with self.assertRaises(recovery.RecoveryError):
                    recovery.validate_repo(source)

    def test_only_snapshot_with_expected_vault_and_staging_paths(self):
        self.assertEqual(recovery.expected_snapshot_paths(GOOD_PATHS), STAGE)
        for paths in [
            [], [STAGE], [recovery.EVIDENCE_PATH],
            [recovery.EVIDENCE_PATH, "/etc/hosts"],
            [recovery.EVIDENCE_PATH, recovery.STAGING_PARENT + "/.evidence-staging.abc/../etc"],
            [recovery.EVIDENCE_PATH, STAGE, "/tmp/extra"],
        ]:
            with self.subTest(paths=paths):
                with self.assertRaises(recovery.RecoveryError):
                    recovery.expected_snapshot_paths(paths)

    def test_explicit_identity_and_tag_are_mandatory(self):
        row = {
            "id": GOOD_ID, "paths": GOOD_PATHS,
            "tags": [recovery.SNAPSHOT_TAG], "time": "2026-11-25T00:00:00Z",
        }
        choice, stage = recovery.select_snapshot([row], GOOD_ID)
        self.assertEqual(choice["id"], GOOD_ID)
        self.assertEqual(stage, STAGE)
        for rows, identity in [
            ([row], "b" * 64),
            ([{**row, "tags": ["wrong-tag"]}], GOOD_ID),
            ([{**row, "paths": ["/etc/hosts"]}], GOOD_ID),
            ([row, row], GOOD_ID),
        ]:
            with self.assertRaises(recovery.RecoveryError):
                recovery.select_snapshot(rows, identity)

    def test_disallows_backup_origin_host_as_independent_recovery(self):
        origin = {"hostname": "vps.lightworldtech.com"}
        with patch.object(recovery.socket, "gethostname", return_value="vps.lightworldtech.com"), patch.object(
            recovery.socket, "getfqdn", return_value="vps.lightworldtech.com"
        ):
            with self.assertRaises(recovery.RecoveryError):
                recovery.require_different_recovery_host(origin)
        with patch.object(recovery.socket, "gethostname", return_value="recovery02.separate.example.org"), patch.object(
            recovery.socket, "getfqdn", return_value="recovery02.separate.example.org"
        ):
            self.assertEqual(recovery.require_different_recovery_host(origin), "vps.lightworldtech.com")
        with self.assertRaises(recovery.RecoveryError):
            recovery.require_different_recovery_host({"hostname": ""})

    def test_protected_scratch_and_credential_ownership(self):
        with tempfile.TemporaryDirectory(prefix="icommand-driltest-") as folder:
            root = Path(folder)
            root.chmod(0o700)
            credential = root / "secret.txt"
            credential.write_text("synthetic-only-not-a-secret")
            credential.chmod(0o600)
            with synthetic_root_owned(root, credential):
                recovery.protected_file(credential)
                recovery.protected_scratch(root)
                credential.chmod(0o644)
                with self.assertRaises(recovery.RecoveryError):
                    recovery.protected_file(credential)
                credential.chmod(0o600)
                link = root / "linked"
                link.symlink_to(credential)
                with self.assertRaises(recovery.RecoveryError):
                    recovery.protected_file(link)
                root.chmod(0o755)
                with self.assertRaises(recovery.RecoveryError):
                    recovery.protected_scratch(root)

    def test_sftp_requires_root_owned_pinned_host_identity(self):
        with tempfile.TemporaryDirectory() as dirname:
            root = Path(dirname)
            key = root / "id_key"
            hosts = root / "known_hosts"
            key.write_text("synthetic-key-material")
            hosts.write_text("example.org fakehost fakekey")
            key.chmod(0o600)
            hosts.chmod(0o600)
            with synthetic_root_owned(key, hosts):
                options = recovery.sftp_options("sftp", key, hosts)
                self.assertIn("StrictHostKeyChecking=yes", options[1])
                self.assertIn("BatchMode=yes", options[1])
                self.assertIn(str(key), options[1])
                self.assertIn(str(hosts), options[1])
                hosts.write_text("")
                with self.assertRaises(recovery.RecoveryError):
                    recovery.sftp_options("sftp", key, hosts)
                with self.assertRaises(recovery.RecoveryError):
                    recovery.sftp_options("sftp", None, None)

    def test_no_credentials_or_data_in_validation_output(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            root.chmod(0o700)
            password = root / "password"
            password.write_text("synthetic-password-not-real")
            password.chmod(0o600)
            with self.assertRaises(recovery.RecoveryError):
                recovery.run_drill(
                    "/tmp/local-repository", password, GOOD_ID, root
                )
            with self.assertRaises(recovery.RecoveryError):
                recovery.run_drill(
                    "s3:https://safe.example.org/backup", password,
                    "short", root
                )

    def test_report_file_is_private_and_not_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            root.chmod(0o700)
            report_file = root / "report.json"
            report = {"snapshot_id": GOOD_ID, "status": "verified"}
            with synthetic_root_owned(root):
                recovery.write_drill_report(report_file, report)
                self.assertEqual(report_file.stat().st_mode & 0o777, 0o600)
                self.assertEqual(json.loads(report_file.read_text()), report)
                with self.assertRaises(recovery.RecoveryError):
                    recovery.write_drill_report(report_file, report)

    def test_copy_environment_cannot_override_selected_repo(self):
        with patch.dict("os.environ", {
            "RESTIC_REPOSITORY": "/tmp/untrusted",
            "RESTIC_PASSWORD": "SECRET",
            "AWS_ACCESS_KEY_ID": "fake",
        }):
            env = recovery.secure_environment()
            self.assertNotIn("RESTIC_REPOSITORY", env)
            self.assertNotIn("RESTIC_PASSWORD", env)
            self.assertEqual(env["AWS_ACCESS_KEY_ID"], "fake")


if __name__ == "__main__":
    unittest.main(verbosity=2)
