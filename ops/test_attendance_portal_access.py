"""Regression guard for the branch-supervisor attendance review entry point."""
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
class AttendancePortalTests(unittest.TestCase):
    def test_branch_supervisor_reviewer_renders_without_hq_org_selector(self):
        src=(ROOT/"frontend/app/page.tsx").read_text()
        self.assertIn('n.id==="attendance-reviews"',src)
        self.assertIn('(orgId===null || g.organisation_id===orgId)',src)
        self.assertIn('section!=="attendance-reviews"',src)
        self.assertIn('<AttendanceCorrections mode="review"',src)
        self.assertIn('<AttendanceCorrections mode="mine"',src)
    def test_corrections_not_presented_as_verified_physical_presence(self):
        src=(ROOT/"frontend/components/AttendanceCorrections.tsx").read_text()
        self.assertIn('not verified GPS, biometrics or independent proof of presence',src)
        self.assertIn('No automatic payroll changes',src)

if __name__=="__main__":
    unittest.main()
