"""Release safety checks for the independent additive 0033 helper.

These are static guards; the historical-ORM write regression and isolated
PostgreSQL CI provide schema-level coverage. Never execute the live helper here.
"""
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


class HandoverFollowupMigrationGuardTests(unittest.TestCase):
    def setUp(self):
        self.path = ROOT / "ops/apply-handover-followup-migration.sh"
        self.script = self.path.read_text()

    def test_shell_syntax(self):
        subprocess.run(["bash", "-n", str(self.path)], check=True)

    def test_exact_additive_target_and_old_runtime_compatibility(self):
        for term in (
            "0032_shifthandover", "0033_handover_followup_policy",
            "connection.vendor == \"postgresql\"",
            "len(operations)==8", "migrations.AddField",
            "migrations.CreateModel", "migrations.AddConstraint",
            'op.field.db_default == "legacy_default"',
            'loader.graph.leaf_nodes("operations")',
            "executor.migration_plan(loader.graph.leaf_nodes())",
            "assert not unexpected", "handover_policy_one_company_default",
            "handover_policy_one_branch_override",
        ):
            self.assertIn(term, self.script)
        self.assertNotIn("manage.py migrate operations 0032", self.script)

    def test_tag_source_lock_and_backup_order(self):
        s = self.script
        for term in (
            "--check", "--apply", ".migration-stage-only", "manifest.json",
            "git/ref/tags/$TAG", "flock -n 8", "flock -n 9",
            "git hash-object", "expected_blob", "IC_EVIDENCE_ALLOW_REAL_CLIENT_UPLOADS",
        ):
            self.assertIn(term, s)
        backup = s.index("systemctl start icommand360-evidence-backup.service")
        verify = s.index("ENCRYPTED_LOCAL_BACKUP_RESTORED_AND_VERIFIED_BEFORE_MIGRATION")
        migrate = s.index("manage.py migrate operations 0033_handover_followup_policy --noinput")
        self.assertLess(backup, verify)
        self.assertLess(verify, migrate)
        self.assertIn("run_backend check", s[verify:migrate])
        self.assertIn("git hash-object", s[verify:migrate])
        self.assertLess(s.index('if [[ "$CMD" = --check ]]'), backup)
        self.assertIn("Never apply schema migrations implicitly.",
                      (ROOT / "ops/deploy-github-runtime.sh").read_text())


if __name__ == "__main__":
    unittest.main()
