"""Safety checks for the one-off additive attendance migration."""
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]

class AttendanceMigrationGuardTests(unittest.TestCase):
    def setUp(self):
        self.deploy=(ROOT/"ops/deploy-github-runtime.sh").read_text()
        self.migrate=(ROOT/"ops/apply-attendance-migration.sh").read_text()

    def test_no_implicit_migration_in_normal_deployment(self):
        self.assertIn('manage.py migrate --check --noinput',self.deploy)
        self.assertIn('if [[ "$CMD" = prepare ]]; then',self.deploy)
        self.assertIn('LIVE_WEB_API_DB_UNCHANGED',self.deploy)
        self.assertNotIn('manage.py migrate operations 0031_',self.deploy)

    def test_migration_explicitly_only_new_table_and_encrypted_restore(self):
        for s in ("migrations.CreateModel","migrations.AddConstraint",
                  'operations[0].name=="AttendanceCorrection"',
                  "unexpected", "0030_incidentevidence_retention_last_review_note_and_more",
                  "systemctl start icommand360-evidence-backup.service",
                  "ENCRYPTED_LOCAL_BACKUP_RESTORED_AND_VERIFIED_BEFORE_MIGRATION",
                  "manage.py migrate operations 0031_attendancecorrection --noinput"):
            self.assertIn(s,self.migrate)
        self.assertNotIn('manage.py flush',self.migrate)
        self.assertNotIn('migrate operations zero',self.migrate)

    def test_migration_plan_uses_supported_django_executor(self):
        self.assertIn("from django.db.migrations.executor import MigrationExecutor", self.migrate)
        self.assertIn("executor=MigrationExecutor(connection)", self.migrate)
        self.assertIn("plan=executor.migration_plan([node])", self.migrate)
        self.assertNotIn("loader.migration_plan(", self.migrate)

    def test_existing_customer_data_and_services_preserved(self):
        self.assertIn("lightworld-deploy/heavy-deploy.lock",self.migrate)
        self.assertIn("IC_EVIDENCE_ROOT=/home/lightworld/webapps/cedar-command360/backend/private-evidence",self.migrate)
        self.assertNotIn("systemctl restart cedar-command360",self.migrate)
        self.assertNotIn("rm -rf",self.migrate)

if __name__=="__main__":
    unittest.main()
