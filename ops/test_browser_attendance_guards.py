"""A browser test must never use live tenants, credentials or the shared VPS."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]

class BrowserAttendanceCIContractTests(unittest.TestCase):
    def test_synthetic_browser_data_is_ci_and_sqlite_only(self):
        seed = (ROOT / "tests/browser/seed_attendance.py").read_text()
        self.assertIn('os.environ.get("CI", "").lower() != "true"', seed)
        self.assertIn('os.environ.get("DJANGO_TESTING") != "1"', seed)
        self.assertIn('connection.vendor != "sqlite"', seed)
        self.assertIn('os.environ["RUNNER_TEMP"]', seed)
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
        self.assertIn("sqlite:///$" + "{RUNNER_TEMP}/icommand-browser-acceptance.sqlite3", wf)
        self.assertIn("python tests/browser/seed_attendance.py", wf)
        self.assertIn("python tests/browser/test_attendance.py", wf)
        self.assertIn("pnpm --dir frontend build", wf)
        self.assertIn("timeout-minutes: 20", wf)
        self.assertNotIn("vps.lightworldtech.com", wf)

if __name__ == "__main__":
    unittest.main()
