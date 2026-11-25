"""Regression protections for bounded release retention on the shared VPS."""
from pathlib import Path
import unittest

SCRIPT = Path(__file__).with_name("prune-runtime-releases.sh")

class ScopedRetentionTests(unittest.TestCase):
    def setUp(self):
        self.source = SCRIPT.read_text()

    def test_default_timer_preserves_thirty_day_age_gate(self):
        self.assertIn('MODE="${1:---dry-run}"', self.source)
        self.assertIn('-mtime +29', self.source)
        self.assertIn('(( count > 2 ))', self.source)

    def test_manual_early_cleanup_only_when_two_full_python_releases_exist(self):
        self.assertIn('--apply-superseded', self.source)
        self.assertIn('for protected in "$active" "$rollback"', self.source)
        self.assertIn('python-deps/django/__init__.py', self.source)
        self.assertIn('python-deps/gunicorn/__init__.py', self.source)
        self.assertIn('[[ ! -e "$dir/python-deps" ]]', self.source)
        self.assertIn('not j.get("python_dependencies")', self.source)

    def test_rollback_and_private_files_are_protected(self):
        self.assertIn('[[ "$dir" != "$active" && "$dir" != "$rollback" ]]', self.source)
        self.assertIn('! -name .github-verified', self.source)
        self.assertIn("-name '.env'", self.source)
        self.assertIn('grep -Fx -- "SHA256SUMS"', self.source)
        self.assertIn('lightworld-deploy/heavy-deploy.lock', self.source)
        self.assertIn('rm -rf --one-file-system -- "$dir"', self.source)

if __name__ == '__main__':
    unittest.main()
