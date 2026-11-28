"""Static checks only. Never execute the live migration helper from CI."""
from pathlib import Path
import subprocess
import unittest
import hashlib

ROOT = Path(__file__).resolve().parents[1]
TARGETS = {
    "0034_handover_reminder": "0c56d2444b98755282dca7f288817ff98a375fd1",
    "0035_handover_escalation": "be1b2cada9bd1651fc813da904f8f474431e6628",
    "0036_handover_client_submission": "b55473addae1335506f05d347967bb66bf3a0918",
    "0037_equipment_custody": "72f2baf949d99fbb7b76651a831c5839ddd7df06",
    "0038_equipment_recovery": "97dd0be816cc25b257f5d038704a187d4bce89da",
    "0039_offline_duty_receipt": "78f0c227dca40a54b5df0a6e2a05e039d48d4e19",
    "0040_shift_staffing_target": "35774cc828d931acf6c2db912c907f4aa0abed6a",
    "0041_contract_response_target": "fce1f7aa32ea95041bf481815237e615f199e494",
    "0042_workforce_review": "9bfa1cfea05544c8e2e51d2ba2403628692420ca",
    "0043_scan_checkpoint": "828d0c4491c9d3654193f8e6ac953166e652ebe9",
    "0044_customer_credit_proposal": "9e95779d4821c2a32465ca9dc3c689457868b64a",
    "0045_payroll_adjustment_proposal": "7fab49bdd2bebecbe0e87a75c7dd21405e8c7c31",
    "0046_tenant_plan_proposal": "c668998518e492b0f166d61e062fb33e5a9c8534",
    "0047_post_proof": "b4ee9d08248c48b81ef0e5e6649771603fb07e87",
    "0048_client_service_release": "6d721b57c33ec27c22674631e1c63e56a7804f00",
    "0049_site_location_policy": "190900a2e3db7eb108b68f095dd64aa933261cd0",
    "0050_payroll_release_review": "e562d958e5e61fc3aada2c3ebe8b8cb421e941c3"
}

class AdditiveMigrationGuardTests(unittest.TestCase):
    def test_shell_syntax_and_pinned_reviewed_blobs(self):
        path = ROOT / "ops/apply-handover-additive-migration.sh"
        subprocess.run(["bash","-n",str(path)],check=True)
        script = path.read_text()
        for name, expected in TARGETS.items():
            blob = (ROOT / "backend/operations/migrations" / (name+".py")).read_bytes()
            sha = hashlib.sha1(b"blob "+str(len(blob)).encode()+b"\0"+blob).hexdigest()
            self.assertEqual(sha,expected,name)
            self.assertIn("PINNED_BLOB="+expected,script)

    def test_exact_target_and_prebackup_gates(self):
        s = (ROOT / "ops/apply-handover-additive-migration.sh").read_text()
        for token in ("flock -n 8","flock -n 9",".migration-stage-only","git hash-object",
                      "loader.graph.leaf_nodes","assert not unexpected","connection.vendor",
                      "IC_EVIDENCE_ALLOW_REAL_CLIENT_UPLOADS","assert actual==expected[target]",
                      "op.field.db_default is False","expected_blob"):
            self.assertIn(token,s)
        backup=s.index("systemctl start icommand360-evidence-backup.service")
        migration=s.index('manage.py migrate operations "$IC_MIGRATION_TARGET" --noinput')
        self.assertLess(backup,migration)
        self.assertIn("run_backend check",s[backup:migration])
        self.assertLess(s.index('if [[ "$CMD" = --check ]]'),backup)
        self.assertNotIn("manage.py migrate --fake",s)
