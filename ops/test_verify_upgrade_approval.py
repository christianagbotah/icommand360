from datetime import datetime, timedelta, timezone
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('approval', Path(__file__).with_name('verify-upgrade-approval.py'))
a = importlib.util.module_from_spec(spec)
spec.loader.exec_module(a)


class UpgradeApprovalTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 30, 1, tzinfo=timezone.utc)
        self.kwargs = dict(tag='icommand360-v0.4.3', source='a'*40, baseline='b'*40,
                           plan='c'*64, host='synthetic-source', now=self.now)
        self.digest = 'd'*64
        self.approval = dict(schema_version=1, tag=self.kwargs['tag'], candidate_sha='a'*40,
                             baseline_sha='b'*40, plan_sha256='c'*64, independent_report_sha256=self.digest,
                             approved_at=(self.now-timedelta(minutes=30)).isoformat(),
                             expires_at=(self.now+timedelta(hours=1)).isoformat(),
                             operator_approval_reference='CHANGE-001', independent_review_reference='REVIEW-001',
                             independent_key_escrow_reference='ESCROW-001', database_restore_rehearsal_reference='RESTORE-001')
        self.remote = dict(schema_version=1, remote_snapshot_id='e'*64, provider_type='sftp',
                           snapshot_time=(self.now-timedelta(hours=2)).isoformat(),
                           verified_at=(self.now-timedelta(hours=1)).isoformat(),
                           restored_database_and_all_evidence_sha256=True)
        self.report = dict(schema_version=1, snapshot_id='e'*64, provider_type='sftp',
                           snapshot_time=self.remote['snapshot_time'], verified_at=self.remote['verified_at'],
                           recovery_host='synthetic-independent', source_backup_host=self.kwargs['host'],
                           database_and_evidence_sha256_verified=True, production_database_modified=False,
                           plaintext_removed_after_verification=True)

    def validate(self, approval=None, report=None, remote=None):
        return a.validate(approval if approval is not None else self.approval,
                          report if report is not None else self.report, self.digest,
                          remote if remote is not None else self.remote, **self.kwargs)

    def test_exact_approval_is_eligible(self):
        self.assertTrue(self.validate())

    def test_mismatched_release_approval_and_time_refused(self):
        for change in ({'plan_sha256':'f'*64}, {'baseline_sha':'f'*40}, {'candidate_sha':'f'*40},
                       {'independent_report_sha256':'f'*64}, {'expires_at':self.now.isoformat()},
                       {'expires_at':(self.now+timedelta(hours=5)).isoformat()},
                       {'independent_review_reference':'CHANGE-001'}, {'database_restore_rehearsal_reference':''}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.validate(approval={**self.approval, **change})

    def test_independent_snapshot_and_host_evidence_refused(self):
        for change in ({'recovery_host':'SYNTHETIC-SOURCE'}, {'source_backup_host':'other'},
                       {'snapshot_id':'f'*64}, {'database_and_evidence_sha256_verified':False},
                       {'production_database_modified':True}, {'plaintext_removed_after_verification':False},
                       {'verified_at':(self.now+timedelta(seconds=1)).isoformat()},
                       {'snapshot_time':(self.now-timedelta(days=2)).isoformat()}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.validate(report={**self.report, **change})
        with self.assertRaises(ValueError): self.validate(remote={**self.remote,'restored_database_and_all_evidence_sha256':False})

    def test_private_receipt_refuses_links_permissions_and_oversized_data(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'approval.json'; path.write_text(json.dumps(self.approval)); path.chmod(0o600)
            self.assertEqual(a.read_private(path, owner=os.getuid())[0], self.approval)
            path.chmod(0o644)
            with self.assertRaises(ValueError): a.read_private(path, owner=os.getuid())
            path.chmod(0o600)
            other=Path(folder)/'alias';os.link(path,other)
            with self.assertRaises(ValueError): a.read_private(path, owner=os.getuid())
            other.unlink();other.symlink_to(path)
            with self.assertRaises(OSError): a.read_private(other, owner=os.getuid())
            path.write_text(' '*16385)
            with self.assertRaises(ValueError): a.read_private(path, owner=os.getuid())


if __name__ == '__main__':
    unittest.main()
