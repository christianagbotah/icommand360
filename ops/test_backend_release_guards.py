"""Read-only regression checks for coordinated GitHub runtime deployment guards."""
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]


class BackendReleaseGuardTests(unittest.TestCase):
    def test_private_evidence_vault_remains_on_stable_path(self):
        script=(ROOT/"ops/deploy-github-runtime.sh").read_text()
        self.assertIn("export IC_EVIDENCE_ROOT=/home/lightworld/webapps/cedar-command360/backend/private-evidence",script)
        self.assertIn('cursor.execute("SELECT 1")',script)
        self.assertIn("manage.py migrate --check --noinput",script)

    def test_backend_is_rehearsed_before_current_symlink_moves(self):
        script=(ROOT/"ops/deploy-github-runtime.sh").read_text()
        self.assertLess(script.index("NEXT_GITHUB_DJANGO_RELEASE_COMPATIBLE"),
                        script.index('python3 "$SCRIPT_DIR/activate-runtime.py" "$sha"'))
        helper=(ROOT/"ops/activate-runtime.py").read_text()
        self.assertIn("run(\'systemctl\',\'restart\',*SERVICES)",helper)
        self.assertIn("ACTIVATION_FAILED_ROLLBACK_VERIFIED",helper)
        self.assertIn("ACTIVATION_FAILED_ROLLBACK_UNVERIFIED",helper)
        self.assertIn("Canonical backend path required",script)
        self.assertIn("fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)",helper)
        self.assertIn("verify_locks(((8,",helper)
        self.assertIn("heavy-deploy.lock",helper)
        self.assertNotIn("systemctl daemon-reload",script)
        self.assertLess(script.index("backend_managed=0"),script.index("GITHUB_HOSTED_RELEASE_RESTORED_AND_SMOKED"))

    def test_prepare_stages_unapproved_migration_without_a_live_switch(self):
        script=(ROOT/"ops/deploy-github-runtime.sh").read_text()
        self.assertIn('[[ "$CMD" != prepare ]]', script)
        self.assertIn('if [[ "$CMD" = prepare ]]; then', script)
        self.assertIn('LIVE_WEB_API_DB_UNCHANGED', script)
        self.assertLess(script.index('if [[ "$CMD" = prepare ]]; then'),
                        script.index('python3 "$SCRIPT_DIR/activate-runtime.py" "$sha"'))
        self.assertLess(script.index('MIGRATION_PACKAGE_PREPARED'),
                        script.index('> "$release/.github-verified"'))

    def test_integrated_plan_is_read_only_and_before_live_switch(self):
        script=(ROOT/"ops/deploy-github-runtime.sh").read_text()
        block=script[script.index('if [[ "$CMD" = plan-chain ]]; then'):script.index("# Once Django runs from runtime/current")]
        self.assertIn("verify",script[:script.index('if [[ "$CMD" = plan-chain ]]; then')])
        self.assertIn(".migration-stage-only",block)
        self.assertIn("manage.py plan_runtime_upgrade",block)
        self.assertIn("exit 0",block)
        self.assertNotIn("manage.py migrate ",block)
        self.assertNotIn("systemctl restart",block)
        command=(ROOT/"backend/operations/management/commands/plan_runtime_upgrade.py").read_text()
        for token in ("READ ONLY","SHOW transaction_read_only","transaction.set_rollback(True)",
                      "verify_pinned_files","approved_suffix","check_consistent_history","IC_EVIDENCE_ALLOW_REAL_CLIENT_UPLOADS"):
            self.assertIn(token,command)
        self.assertNotIn("executor.migrate(",command)

    def test_staging_guard_precedes_extraction_and_marker_write(self):
        script=(ROOT/"ops/deploy-github-runtime.sh").read_text()
        check='verify_stage_target "$release"'
        self.assertEqual(script.count(check),3)
        self.assertLess(script.index(check),script.index('tar --extract'))
        self.assertLess(script.rindex(check),script.index('> "$release/.migration-stage-only"'))
        self.assertIn('source "$SCRIPT_DIR/stage-guard.sh"',script)

    def test_atomic_chain_requires_approval_backup_and_protected_copy(self):
        script=(ROOT/"ops/deploy-github-runtime.sh").read_text()
        import subprocess
        subprocess.run(["bash","-n",str(ROOT/"ops/deploy-github-runtime.sh")],check=True)
        start=script.index('release="$RUNTIME/releases/$sha"')
        end=script.index('if [[ "$CMD" = prepare || "$CMD" = plan-chain ]]',start)
        block=script[start:end]
        for token in ("verify-upgrade-approval.py","runtime-release.yml/runs","chown -hR root:lightworld",
                      "PLAN_SHA256=","verified-local-snapshot.json","systemctl start icommand360-evidence-backup.service"):
            self.assertIn(token,block)
        self.assertLess(block.index("systemctl start icommand360-evidence-backup.service"),block.index("run_chain apply"))
        self.assertNotIn("systemctl restart",block)
        command=(ROOT/"backend/operations/management/commands/apply_runtime_upgrade.py").read_text()
        for token in ("transaction.atomic(durable=True)","pg_try_advisory_xact_lock",
                      "checked_release(require_protected=True)","apply_reviewed_suffix(digest)"):
            self.assertIn(token,command)
        self.assertIn("apply_reviewed_suffix(reviewed_digest(remaining))",
            (ROOT/"backend/operations/management/commands/rehearse_runtime_upgrade.py").read_text())

    def test_legacy_backup_is_not_implicitly_rewired(self):
        script=(ROOT/"ops/deploy-github-runtime.sh").read_text()
        self.assertNotIn("systemctl restart icommand360-evidence-backup.service",script)
        self.assertIn("lightworld-deploy/heavy-deploy.lock",script)


if __name__=="__main__":
    unittest.main()
