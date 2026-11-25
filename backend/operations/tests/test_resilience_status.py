"""Platform-only resilience endpoint: no cross-tenant infrastructure disclosure."""
import json
import os
import stat
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from operations import resilience_views
from operations.models import AccessGrant, Organisation

ROUTE = "/api/v1/system/resilience/"


class PlatformResilienceAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.platform = User.objects.create_superuser(
            username="resilience-admin", email="admin@security.invalid",
            password="synthetic-only"
        )
        cls.tenant_hq = User.objects.create_user(
            username="tenant-hq-security", password="synthetic-only"
        )
        cls.tenant_branch = User.objects.create_user(
            username="tenant-branch-security", password="synthetic-only"
        )
        org = Organisation.objects.create(
            name="Fictional Security Organisation", slug="resilience-security"
        )
        AccessGrant.objects.create(
            user=cls.tenant_hq, organisation=org, role="executive"
        )
        AccessGrant.objects.create(
            user=cls.tenant_branch, organisation=org, role="operations"
        )

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ic-system-status-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.root.chmod(0o750)
        self.summary = self.root / "summary.json"
        override = override_settings(IC_RESILIENCE_SUMMARY_FILE=self.summary)
        override.enable()
        self.addCleanup(override.disable)
        self.api = APIClient()
        self.payload = {
            "schema_version": 1,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "overall": "attention",
            "local_backup": {
                "state": "healthy", "hours_since_snapshot": 1.6,
                "verified_restore": True, "schedule_active": True,
            },
            "malware_scanner": {
                "state": "healthy", "signature_hours_old": 2,
                "self_test_hours_ago": .5, "self_test_passed": True,
                "schedule_active": True,
            },
            "offsite_backup": {
                "state": "not_configured",
                "independent_recovery_certified": False,
            },
            "storage": {
                "state": "warning", "used_percent": 91, "free_gb": 28.8,
            },
            "real_client_evidence_uploads": "approval_required",
            "alerts": [{
                "code": "OFFSITE_RECOVERY_NOT_CERTIFIED",
                "severity": "warning",
                "title": "Independent disaster recovery not certified",
                "action": "Perform a supervised independent-host restore.",
            }],
        }
        self.write()
        # CI runs without root privileges. Only synthetic fixture ownership is
        # projected as root; actual modes, file bytes, symlinks and production
        # permission validation are still exercised unchanged.
        real_path_stat = Path.stat
        real_fd_stat = os.fstat

        def with_root_uid(info):
            fields = list(info)
            fields[4] = 0  # st_uid; fixture files are never chowned
            return os.stat_result(fields)

        def directory_stat(path, *args, **kwargs):
            info = real_path_stat(path, *args, **kwargs)
            return with_root_uid(info) if path == self.root else info

        def summary_fd_stat(fd):
            info = real_fd_stat(fd)
            try:
                expected = real_path_stat(self.summary)
            except OSError:
                return info
            if (info.st_dev, info.st_ino) == (expected.st_dev, expected.st_ino):
                return with_root_uid(info)
            return info

        parent_patch = patch.object(Path, "stat", directory_stat)
        fd_patch = patch.object(resilience_views.os, "fstat", summary_fd_stat)
        parent_patch.start()
        self.addCleanup(parent_patch.stop)
        fd_patch.start()
        self.addCleanup(fd_patch.stop)

    def write(self):
        self.summary.write_text(json.dumps(self.payload))
        self.summary.chmod(0o640)

    def test_unauthenticated_user_is_blocked(self):
        response = self.api.get(ROUTE)
        self.assertIn(response.status_code, (401, 403))

    def test_both_tenant_head_office_and_branch_are_forbidden(self):
        for user in (self.tenant_hq, self.tenant_branch):
            self.api.force_authenticate(user=user)
            response = self.api.get(ROUTE)
            self.assertEqual(response.status_code, 403)
            self.assertNotIn("local_backup", response.data)

    def test_only_superuser_receives_redacted_status(self):
        self.api.force_authenticate(user=self.platform)
        self.payload["local_backup"]["password"] = "never-expose-this"
        self.payload["offsite_backup"]["repository_url"] = "s3:https://private.invalid"
        self.payload["private_snapshot_id"] = "secret-id"
        self.payload["alerts"][0]["password"] = "do-not-expose"
        self.write()
        response = self.api.get(ROUTE)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["local_backup"]["state"], "healthy")
        self.assertFalse(response.data["offsite_backup"]["independent_recovery_certified"])
        self.assertNotIn("never-expose-this", json.dumps(response.data))
        self.assertNotIn("private.invalid", json.dumps(response.data))
        self.assertNotIn("private_snapshot_id", response.data)
        self.assertNotIn("repository_url", response.data["offsite_backup"])
        self.assertNotIn("password", response.data["alerts"][0])
        self.assertEqual(response["Cache-Control"], "no-store, max-age=0")

    def test_malformed_alerts_are_not_trusted_or_reflected(self):
        self.api.force_authenticate(user=self.platform)
        self.payload["alerts"] = [{"code": "invented_alert",
                                  "severity": "warning", "title": "Bad",
                                  "action": "Do nothing"}]
        self.write()
        self.assertEqual(self.api.get(ROUTE).status_code, 503)
        self.payload["alerts"] = [{
            "code": "VPS_DISK_CAPACITY", "severity": "critical", "title": "Too long",
            "action": "x" * 500,
        }]
        self.write()
        self.assertEqual(self.api.get(ROUTE).status_code, 503)

    def test_missing_stale_and_unsafe_summary_fail_closed(self):
        self.api.force_authenticate(user=self.platform)
        self.summary.unlink()
        self.assertEqual(self.api.get(ROUTE).status_code, 503)
        self.payload["generated_at"] = (
            datetime.now(timezone.utc) - timedelta(hours=2)
        ).isoformat()
        self.write()
        self.assertEqual(self.api.get(ROUTE).status_code, 503)
        self.payload["generated_at"] = datetime.now(timezone.utc).isoformat()
        self.write()
        self.summary.chmod(0o666)
        self.assertEqual(self.api.get(ROUTE).status_code, 503)
        self.summary.chmod(0o640)
        self.assertEqual(self.api.get(ROUTE).status_code, 200)

    def test_symlinked_summary_or_fake_completion_not_trusted(self):
        self.api.force_authenticate(user=self.platform)
        target = self.root / "actual.json"
        target.write_text(self.summary.read_text())
        target.chmod(0o640)
        self.summary.unlink()
        self.summary.symlink_to(target)
        self.assertEqual(self.api.get(ROUTE).status_code, 503)
        self.summary.unlink()
        self.payload["real_client_evidence_uploads"] = "enabled"
        self.write()
        self.assertEqual(self.api.get(ROUTE).status_code, 503)
