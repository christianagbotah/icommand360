"""Static safety checks for explicitly-scoped last-duplicate runtime cleanup."""
from pathlib import Path
import unittest
ROOT = Path(__file__).resolve().parents[1]


class LegacyRetirementTests(unittest.TestCase):
    def test_quarantine_before_cleanup_and_backup_dryrun_gate(self):
        text=(ROOT/"ops/retire-legacy-python-venv.sh").read_text()
        self.assertIn('MODE="${1:---dry-run}"', text)
        self.assertLess(text.index('mv -T -- "$VENV" "$QUARANTINE"'),
                        text.index('rm -rf --one-file-system -- "$QUARANTINE"'))
        self.assertIn("systemctl start icommand360-evidence-backup.service",text)
        self.assertIn("restore_old_venv",text)

    def test_only_exact_project_private_venv_may_be_removed(self):
        text=(ROOT/"ops/retire-legacy-python-venv.sh").read_text()
        self.assertIn('ROOT=/home/lightworld/webapps/cedar-command360',text)
        self.assertIn('VENV="$ROOT/backend/.venv"',text)
        self.assertIn('ROLLBACK',text.upper())
        self.assertNotIn('rm -rf -- "$ROOT"',text)
        self.assertIn('lightworld-deploy/heavy-deploy.lock',text)


if __name__ == "__main__":
    unittest.main()
