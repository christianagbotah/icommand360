"""Read-only resilience monitor checks. No production service mutations."""
import importlib.util
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from ops.test_support import synthetic_root_owned
from unittest.mock import patch

here=Path(__file__).parent
spec=importlib.util.spec_from_file_location("icommand_resilience_monitor",here/"resilience-monitor.py")
monitor=importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitor)


class ResilienceMonitorTests(unittest.TestCase):
    def setUp(self):
        self.now=datetime.now(timezone.utc)

    def test_restic_nanosecond_fractional_timestamp_and_timezone(self):
        stamp="2026-11-24T19:15:41.961819679-05:00"
        expected=datetime(2026,11,25,0,15,41,tzinfo=timezone.utc)
        self.assertAlmostEqual(monitor.age_hours(expected,stamp),0,places=1)
        self.assertIsNone(monitor.age_hours(expected,"not-a-timestamp"))
        self.assertIsNone(monitor.age_hours(expected,"2026-11-24T19:00:00"))
        self.assertIsNone(monitor.age_hours(expected,"2026-12-31T00:00:00+00:00"))

    def test_systemd_exit_time_converts_EST_and_EDT(self):
        self.assertEqual(monitor.systemd_wallclock_age(
            datetime(2026,11,25,1,0,tzinfo=timezone.utc),
            "Tue 2026-11-24 20:00:00 EST"),0.0)
        self.assertEqual(monitor.systemd_wallclock_age(
            datetime(2026,7,2,1,0,tzinfo=timezone.utc),
            "Wed 2026-07-01 21:00:00 EDT"),0.0)
        self.assertIsNone(monitor.systemd_wallclock_age(self.now,"unknown time"))

    def test_local_backup_missing_and_stale_never_healthy(self):
        with tempfile.TemporaryDirectory() as folder:
            proof=Path(folder)/"receipt.json"
            with patch.object(monitor,"LOCAL_PROOF",proof),patch.object(
                monitor,"systemd_ok",return_value=True
            ), synthetic_root_owned(proof):
                self.assertEqual(monitor.backup_health(self.now)["state"],"stale")
                proof.write_text(json.dumps({
                    "schema_version":1,"tag":"icommand360-incident-vault",
                    "snapshot_id":"a"*64,
                    "snapshot_time":(self.now-timedelta(hours=42)).isoformat()
                }))
                proof.chmod(0o600)
                self.assertEqual(monitor.backup_health(self.now)["state"],"stale")
                proof.write_text(json.dumps({
                    "schema_version":1,"tag":"icommand360-incident-vault",
                    "snapshot_id":"a"*64,
                    "snapshot_time":(self.now-timedelta(hours=2)).isoformat()
                }))
                self.assertEqual(monitor.backup_health(self.now)["state"],"healthy")

    def test_offsite_unconfigured_is_never_certified(self):
        with tempfile.TemporaryDirectory() as folder:
            config=Path(folder)/"config.json"
            proof=Path(folder)/"offsite.json"
            with patch.object(monitor,"REMOTE_CONFIG",config),patch.object(monitor,"REMOTE_PROOF",proof), synthetic_root_owned(proof):
                info=monitor.offsite_health()
                self.assertEqual(info["state"],"not_configured")
                self.assertFalse(info["independent_recovery_certified"])
                config.write_text("{}")
                self.assertEqual(monitor.offsite_health()["state"],"not_verified")
                proof.write_text(json.dumps({
                    "restored_database_and_all_evidence_sha256":True,
                    "independent_host_restore_verified":False,
                }))
                proof.chmod(0o600)
                info=monitor.offsite_health()
                self.assertEqual(info["state"],"remote_copy_checked")
                self.assertFalse(info["independent_recovery_certified"])

    def test_storage_warning_and_critical_thresholds(self):
        from collections import namedtuple
        Usage=namedtuple("Usage",["total","used","free"])
        with patch.object(monitor.shutil,"disk_usage",return_value=Usage(100,90,10)):
            self.assertEqual(monitor.disk_health()["state"],"warning")
        with patch.object(monitor.shutil,"disk_usage",return_value=Usage(100,96,4)):
            self.assertEqual(monitor.disk_health()["state"],"critical")

    def test_actionable_alert_queue_is_small_and_has_only_fixed_labels(self):
        warnings = monitor.action_alerts(
            {"state": "failed"}, {"state": "offline"},
            {"state": "not_configured", "independent_recovery_certified": False},
            {"state": "warning"}
        )
        self.assertEqual(len(warnings), 4)
        self.assertEqual(
            {item["code"] for item in warnings},
            {"LOCAL_BACKUP_ATTENTION", "EVIDENCE_SCANNER_ATTENTION",
             "OFFSITE_RECOVERY_NOT_CERTIFIED", "VPS_DISK_CAPACITY"}
        )
        self.assertTrue(all(set(item) == {"code","severity","title","action"}
                            for item in warnings))
        self.assertEqual(len(monitor.action_alerts(
            {"state": "healthy"}, {"state": "healthy"},
            {"state": "certified", "independent_recovery_certified": True},
            {"state": "healthy"}
        )), 0)

    def test_aggregate_does_not_hide_missing_offsite(self):
        with patch.object(monitor,"backup_health",return_value={"state":"healthy"}), patch.object(
            monitor,"scanner_health",return_value={"state":"healthy"}
        ), patch.object(
            monitor,"offsite_health",return_value={"state":"not_configured"}
        ), patch.object(monitor,"disk_health",return_value={"state":"healthy"}):
            self.assertEqual(monitor.collect(self.now)["overall"],"attention")
        with patch.object(monitor,"backup_health",return_value={"state":"failed"}), patch.object(
            monitor,"scanner_health",return_value={"state":"healthy"}
        ), patch.object(
            monitor,"offsite_health",return_value={"state":"not_configured"}
        ), patch.object(monitor,"disk_health",return_value={"state":"healthy"}):
            self.assertEqual(monitor.collect(self.now)["overall"],"critical")


if __name__=="__main__":
    unittest.main(verbosity=2)
