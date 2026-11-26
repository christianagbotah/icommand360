"""Guard against implicit and unrelated live schema migrations."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class HandoverMigrationGuardTests(unittest.TestCase):
    def setUp(self):
        self.script = (ROOT/"ops/apply-handover-migration.sh").read_text()

    def test_exact_target_and_revision(self):
        for term in (
            "0032_shifthandover", "0031_attendancecorrection", r"v0\.4\.",
            "MigrationExecutor(connection)", "one_open_handover_per_outgoing",
            "handover_distinct_assignments", "handover_branch_queue_idx",
            "assert not unexpected",
        ):
            self.assertIn(term, self.script)

    def test_explicit_checks_backup_restore_before_migrate(self):
        s = self.script
        for term in (
            "--check", "--apply", ".migration-stage-only", "manifest.json",
            "git/ref/tags/$TAG", "flock -n 8", "flock -n 9",
            "ENCRYPTED_LOCAL_BACKUP_RESTORED_AND_VERIFIED_BEFORE_MIGRATION",
            "systemctl start icommand360-evidence-backup.service",
            "manage.py migrate operations 0032_shifthandover --noinput",
        ):
            self.assertIn(term, s)
        self.assertLess(
            s.index("ENCRYPTED_LOCAL_BACKUP_RESTORED_AND_VERIFIED_BEFORE_MIGRATION"),
            s.index("manage.py migrate operations 0032_shifthandover --noinput"),
        )

    def test_no_automatic_migration_during_activation(self):
        deploy = (ROOT/"ops/deploy-github-runtime.sh").read_text()
        self.assertIn("Never apply schema migrations implicitly.", deploy)
        self.assertIn("manage.py migrate --check", deploy)


if __name__ == "__main__":
    unittest.main()
