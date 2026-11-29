import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class StageGuardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.releases = self.root / 'releases'
        self.releases.mkdir()
        self.old = self.releases / ('a' * 40)
        self.rollback = self.releases / ('b' * 40)
        self.next = self.releases / ('c' * 40)
        for release in (self.old, self.rollback):
            release.mkdir()
        (self.root / 'current').symlink_to(self.old)
        (self.root / 'rollback').symlink_to(self.rollback)

    def check(self, candidate, expected):
        env = dict(os.environ, RUNTIME=str(self.root))
        result = subprocess.run(['bash', '-ec', 'source "$1"; verify_stage_target "$2"', '_',
                                 str(Path(__file__).with_name('stage-guard.sh')), str(candidate)],
                                env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, expected, result.stderr)

    def test_new_and_existing_unprotected_release(self):
        self.check(self.next, True)
        self.next.mkdir()
        self.check(self.next, True)

    def test_protected_and_symlink_alias(self):
        self.check(self.old, False)
        self.check(self.rollback, False)
        self.next.symlink_to(self.old)
        self.check(self.next, False)

    def test_missing_and_dangling_protected_pointer(self):
        (self.root / 'rollback').unlink()
        self.check(self.next, False)
        (self.root / 'rollback').symlink_to(self.next)
        self.check(self.next, False)

    def test_protected_target_outside_release_directory(self):
        (self.root / 'current').unlink()
        (self.root / 'current').symlink_to(self.root)
        self.check(self.next, False)

    def test_verified_release_cannot_be_reclassified(self):
        self.next.mkdir()
        marker = self.next / ".github-verified"
        marker.touch()
        self.check(self.next, False)
        marker.unlink()
        marker.symlink_to(self.next / "missing")
        self.check(self.next, False)

    def test_malformed_candidate(self):
        self.check(self.releases / 'not-a-sha', False)
        self.check(self.root / ('c' * 40), False)


if __name__ == '__main__':
    unittest.main()
