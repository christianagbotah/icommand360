#!/usr/bin/env python3
"""Match a protected operator approval to exact migration and recovery evidence.
This validates record consistency, not external human identity or key escrow.
"""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import stat

APPROVAL = Path('/etc/icommand360/release-approval.json')
REPORT = Path('/etc/icommand360/independent-recovery-report.json')
REMOTE = Path('/home/lightworld/backups/icommand360/verified-offsite-snapshot.json')
REF = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{5,79}')
HEX40 = re.compile(r'[a-f0-9]{40}')
HEX64 = re.compile(r'[a-f0-9]{64}')


def read_private(path, owner=0):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != owner or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_nlink != 1 or not 0 < info.st_size <= 16384):
            raise ValueError('Invalid protected release evidence file.')
        raw = stream.read(16385)
    if len(raw) > 16384:
        raise ValueError('Oversized release evidence file.')
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError('Invalid release evidence format.')
    return data, hashlib.sha256(raw).hexdigest()


def stamp(value):
    if not isinstance(value, str):
        raise ValueError('Invalid evidence timestamp.')
    value = re.sub(r'(\.\d{6})\d+(?=[+-]\d{2}:\d{2}|Z$)', r'\1', value)
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None:
        raise ValueError('Evidence timestamps require timezone.')
    return result.astimezone(timezone.utc)


def validate(approval, report, report_hash, remote, *, tag, source, baseline, plan, host, now):
    if (not HEX40.fullmatch(source) or not HEX40.fullmatch(baseline) or source == baseline
            or not HEX64.fullmatch(plan) or not re.fullmatch(r'icommand360-v\d+\.\d+\.\d+', tag)):
        raise ValueError('Invalid release identity.')
    expected = {'schema_version': 1, 'tag': tag, 'candidate_sha': source,
                'baseline_sha': baseline, 'plan_sha256': plan, 'independent_report_sha256': report_hash}
    if any(approval.get(key) != value for key, value in expected.items()):
        raise ValueError('Approval does not match candidate, baseline, plan or recovery report.')
    refs = ('operator_approval_reference', 'independent_review_reference',
            'independent_key_escrow_reference', 'database_restore_rehearsal_reference')
    if any(not isinstance(approval.get(key), str) or not REF.fullmatch(approval[key]) for key in refs):
        raise ValueError('Independent external approval references are required.')
    if len({approval[key] for key in refs}) != len(refs):
        raise ValueError('Distinct approval references are required.')
    approved, expires = stamp(approval.get('approved_at')), stamp(approval.get('expires_at'))
    if not approved <= now < expires or expires - approved > timedelta(hours=4):
        raise ValueError('Approval is expired, future-dated or too long-lived.')
    if (report.get('schema_version') != 1 or remote.get('schema_version') != 1
            or report.get('database_and_evidence_sha256_verified') is not True
            or report.get('production_database_modified') is not False
            or report.get('plaintext_removed_after_verification') is not True
            or remote.get('restored_database_and_all_evidence_sha256') is not True):
        raise ValueError('Independent recovery and offsite verification evidence required.')
    if (not isinstance(report.get('recovery_host'), str) or not report['recovery_host']
            or report['recovery_host'].casefold() == host.casefold() or report.get('source_backup_host') != host):
        raise ValueError('Independent recovery host identity is inconsistent.')
    snapshot = report.get('snapshot_id')
    if (not isinstance(snapshot, str) or not HEX64.fullmatch(snapshot)
            or snapshot != remote.get('remote_snapshot_id')
            or report.get('provider_type') != remote.get('provider_type')):
        raise ValueError('Independent report does not match verified offsite snapshot.')
    captured = stamp(report.get('snapshot_time'))
    if captured != stamp(remote.get('snapshot_time')):
        raise ValueError('Offsite snapshot times differ.')
    for verified in (stamp(report.get('verified_at')), stamp(remote.get('verified_at'))):
        if not captured <= verified <= now or now - verified > timedelta(hours=30):
            raise ValueError('Recovery verification is stale or inconsistent.')
    if now - captured > timedelta(hours=30):
        raise ValueError('Independently verified snapshot is stale.')
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tag')
    parser.add_argument('source')
    parser.add_argument('baseline')
    parser.add_argument('plan')
    args = parser.parse_args()
    if os.geteuid() != 0:
        raise SystemExit('Protected root operator required.')
    try:
        approval, _ = read_private(APPROVAL)
        report, digest = read_private(REPORT)
        remote, _ = read_private(REMOTE)
        validate(approval, report, digest, remote, tag=args.tag, source=args.source,
                 baseline=args.baseline, plan=args.plan, host=socket.gethostname(), now=datetime.now(timezone.utc))
    except (OSError, ValueError, TypeError) as exc:
        raise SystemExit('UPGRADE_APPROVAL_REJECTED: '+str(exc) if isinstance(exc, ValueError) else 'UPGRADE_APPROVAL_REJECTED') from exc
    print('UPGRADE_APPROVAL_RECORD_MATCHED')


if __name__ == '__main__':
    main()
