"""Project-only static regression gates for root-owned encrypted backup wrapper."""
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]


class BackupRuntimeSafetyTests(unittest.TestCase):
    def test_backup_uses_one_immutable_verified_github_source(self):
        script=(ROOT/"ops/evidence-backup.sh").read_text()
        self.assertIn('ACTIVE_RELEASE="$(readlink -f "$APP/runtime/current")"',script)
        self.assertIn('RUNTIME_BACKEND="$ACTIVE_RELEASE/backend"',script)
        self.assertIn('RUNTIME_DEPS="$ACTIVE_RELEASE/python-deps"',script)
        self.assertEqual(script.count("/usr/bin/python3.11 manage.py audit_incident_evidence"),3)
        self.assertNotIn(".venv/bin/python",script)

    def test_preserves_canonical_private_data_and_fail_closed_backup(self):
        script=(ROOT/"ops/evidence-backup.sh").read_text()
        for fragment in (
            'EVIDENCE="$BACKEND/private-evidence"',
            'source /home/lightworld/webapps/cedar-command360/backend/.env',
            'export IC_EVIDENCE_ROOT="$IC_PRIVATE_VAULT"',
            'verify_repository "$LOCAL_REPOSITORY"',
            'ENCRYPTED_LOCAL_BACKUP_RESTORED_AND_VERIFIED',
            'OFFSITE_STATUS=NOT_CONFIGURED',
            'if ! cmp -s "$stage/audit.json" "$stage/audit-after.json"; then',
        ):
            self.assertIn(fragment,script)


if __name__ == "__main__":
    unittest.main()
