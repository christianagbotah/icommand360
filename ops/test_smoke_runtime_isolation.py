"""Deployment smoke must never mutate the verified candidate tree."""
from pathlib import Path
import unittest


class SmokeRuntimeIsolationTests(unittest.TestCase):
    def setUp(self):
        self.script = Path(__file__).with_name("deploy-github-runtime.sh").read_text()

    def test_disposable_extraction_is_verified_before_launch(self):
        s = self.script
        start = s.index('smoke_root="$stage/smoke-payload"')
        extract = s.index('--directory "$smoke_root"', start)
        verify = s.index('--tree "$smoke_root"', extract)
        launch = s.index('/usr/bin/node "$smoke_root/frontend/server.js"', verify)
        self.assertLess(start, extract)
        self.assertLess(extract, verify)
        self.assertLess(verify, launch)
        self.assertNotIn('/usr/bin/node "$release/frontend/server.js"', s)

    def test_real_candidate_is_reverified_after_smoke_before_marker_or_activation(self):
        s = self.script
        launch = s.index('/usr/bin/node "$smoke_root/frontend/server.js"')
        stop = s.index("smoke_cleanup\nsmoke_pid=''", launch)
        verify = s.index('--tree "$release"', stop)
        staged = s.index('> "$release/.migration-stage-only"', verify)
        verified = s.index('> "$release/.github-verified"', staged)
        activate = s.index('activate-runtime.py', verified)
        self.assertLess(launch, stop)
        self.assertLess(stop, verify)
        self.assertLess(verify, staged)
        self.assertLess(staged, verified)
        self.assertLess(verified, activate)


if __name__ == "__main__":
    unittest.main()
