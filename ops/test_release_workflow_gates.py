"""Source-level assertions; execution of the GitHub workflow is a separate gate."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]

class ReleaseWorkflowGates(unittest.TestCase):
    def test_runtime_packaging_and_publication_require_full_checks_and_browser(self):
        source = (ROOT / ".github/workflows/runtime-release.yml").read_text()
        self.assertIn("uses: ./.github/workflows/checks.yml", source)
        self.assertIn("uses: ./.github/workflows/browser-acceptance.yml", source)
        self.assertIn("needs: [source-verification, full-verification, browser-verification]", source)
        self.assertIn("needs: [source-verification, full-verification, browser-verification, runtime-bundle]", source)
        self.assertIn('git merge-base --is-ancestor "$GITHUB_SHA" origin/main', source)

    def test_reusable_checks_include_database_and_dependency_gates(self):
        checks = (ROOT / ".github/workflows/checks.yml").read_text()
        browser = (ROOT / ".github/workflows/browser-acceptance.yml").read_text()
        for workflow in (checks, browser):
            self.assertIn("workflow_call:", workflow)
            self.assertIn("postgres:16", workflow)
            self.assertIn("runtime-requirements.lock", workflow)
        self.assertIn("python -m pip_audit --strict", checks)
        self.assertIn("pnpm --dir frontend audit --prod --audit-level high", checks)
        self.assertIn("python tests/browser/isolated_db.py", browser)
        self.assertIn("test_handover_pagination.py", browser)

if __name__ == "__main__":
    unittest.main()
