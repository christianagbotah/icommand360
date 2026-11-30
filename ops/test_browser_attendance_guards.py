"""A browser test must never use live tenants, credentials or the shared VPS."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]

class BrowserAttendanceCIContractTests(unittest.TestCase):
    def test_synthetic_browser_data_requires_disposable_ci_database(self):
        seed = (ROOT / "tests/browser/seed_attendance.py").read_text()
        self.assertIn('os.environ.get("CI", "").lower() != "true"', seed)
        self.assertIn('os.environ.get("DJANGO_TESTING") != "1"', seed)
        guard = (ROOT / "tests/browser/isolated_db.py").read_text()
        self.assertIn("assert_isolated_db()", seed)
        self.assertIn('os.environ.get("GITHUB_ACTIONS")!="true"', guard)
        self.assertIn('connection.vendor!="postgresql"', guard)
        self.assertIn('cfg["HOST"]', guard)
        self.assertIn('"55432"', guard)
        self.assertIn('SELECT current_database(), current_user', guard)
        self.assertIn('os.environ["RUNNER_TEMP"]', guard)
        self.assertIn('settings.IC_EVIDENCE_ALLOW_REAL_CLIENT_UPLOADS', guard)
        self.assertNotIn("create_superuser", seed)
        self.assertNotIn("icommand360.lightworldtech.com", seed)

    def test_browser_only_targets_loopback_and_real_confirmation(self):
        script = (ROOT / "tests/browser/test_attendance.py").read_text()
        self.assertIn('origin != "http://127.0.0.1:3158"', script)
        self.assertIn('get_by_role("alertdialog")', script)
        self.assertIn("BROWSER_CROSS_BRANCH_DATA_ISOLATION_PASSED", script)
        self.assertIn("BROWSER_MOBILE_390PX_SUPERVISOR_REVIEW_PASSED", script)
        self.assertNotIn("icommand360.lightworldtech.com", script)

    def test_github_runner_only_executes_ephemeral_full_stack(self):
        wf = (ROOT / ".github/workflows/browser-acceptance.yml").read_text()
        self.assertIn("workflow_dispatch:", wf)
        self.assertIn("image: postgres:16", wf)
        self.assertIn("55432:5432", wf)
        self.assertIn("python tests/browser/isolated_db.py", wf)
        self.assertLess(wf.index("python tests/browser/isolated_db.py"), wf.index("python backend/manage.py migrate"))
        self.assertIn("IC_EVIDENCE_ALLOW_REAL_CLIENT_UPLOADS: '0'", wf)
        self.assertIn("python tests/browser/seed_attendance.py", wf)
        self.assertIn("python tests/browser/test_attendance.py", wf)
        self.assertIn("pnpm --dir frontend build", wf)
        self.assertIn("timeout-minutes: 25", wf)
        self.assertNotIn("vps.lightworldtech.com", wf)

if __name__ == "__main__":
    unittest.main()
