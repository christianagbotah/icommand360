from decimal import Decimal
import uuid
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from operations.models import Organisation,Branch,Employee,AccessGrant,PayrollRun,Payslip,PayrollReleaseReview,JournalEntry,Payment


class PayrollReleaseReviewTests(TestCase):
    def setUp(self):
        self.org=Organisation.objects.create(name="Synthetic payroll readiness",slug="synthetic-payroll-ready")
        self.branch=Branch.objects.create(organisation=self.org,code="ACC",name="Accra")
        self.run=PayrollRun.objects.create(organisation=self.org,branch=self.branch,
            period_month=timezone.localdate().replace(day=1),status="approved")
        employee=Employee.objects.create(organisation=self.org,branch=self.branch,employee_number="PAY-01",
            first_name="Synthetic",last_name="Guard",role="guard")
        self.slip=Payslip.objects.create(payroll_run=self.run,employee=employee,basic=Decimal("1000.00"),
            allowances=Decimal("100.00"),deductions=Decimal("50.00"),net_pay=Decimal("1050.00"))
        User=get_user_model()
        self.requester=User.objects.create_user("synthetic-payroll-finance")
        self.reviewer=User.objects.create_user("synthetic-payroll-reviewer")
        self.branch_finance=User.objects.create_user("synthetic-payroll-branch")
        AccessGrant.objects.create(user=self.requester,organisation=self.org,role="finance")
        AccessGrant.objects.create(user=self.reviewer,organisation=self.org,role="executive")
        AccessGrant.objects.create(user=self.branch_finance,organisation=self.org,branch=self.branch,role="finance")
        self.api=APIClient();self.api.force_authenticate(user=self.requester)
        self.root="/api/v1/payroll/release-reviews/"
        self.body={"run":self.run.pk,"kind":"payout","channel":"momo","submission_id":str(uuid.uuid4()),
            "approval_reference":"SYNTHETIC-PROVIDER-001","policy_version":"SYNTHETIC-POLICY-001",
            "reason":"Synthetic provider readiness source review."}
        self.review={"action":"review","note":"Synthetic independent recorded payroll review."}

    def test_independent_review_no_external_action_or_posting(self):
        before=(JournalEntry.objects.count(),Payment.objects.count())
        first=self.api.post(self.root,self.body,format="json")
        self.assertEqual(first.status_code,201,first.data)
        self.assertTrue(self.api.post(self.root,self.body,format="json").data["replayed"])
        path=f"{self.root}{first.data['id']}/decision/"
        self.assertEqual(self.api.post(path,self.review,format="json").status_code,403)
        self.api.force_authenticate(user=self.branch_finance)
        self.assertEqual(self.api.get(self.root).status_code,403)
        self.assertEqual(self.api.post(path,self.review,format="json").status_code,404)
        self.api.force_authenticate(user=self.reviewer)
        response=self.api.post(path,self.review,format="json")
        self.assertEqual(response.status_code,200,response.data)
        self.assertFalse(response.data["external_payment_sent"])
        self.assertFalse(response.data["statutory_return_filed"])
        summary=self.api.get(f"{self.root}{first.data['id']}/summary/")
        self.assertEqual(summary.status_code,200,summary.data)
        self.assertFalse(summary.data["certified"])
        self.assertEqual(summary.data["snapshot"]["net_pay"],"1050.00")
        self.run.refresh_from_db();self.slip.refresh_from_db()
        self.assertEqual(self.run.status,"approved")
        self.assertEqual(self.slip.net_pay,Decimal("1050.00"))
        self.assertEqual((JournalEntry.objects.count(),Payment.objects.count()),before)

    def test_stale_source_and_withdrawn_readiness(self):
        first=self.api.post(self.root,self.body,format="json")
        self.assertEqual(first.status_code,201,first.data)
        self.slip.basic+=Decimal("1.00");self.slip.net_pay+=Decimal("1.00")
        self.slip.save(update_fields=["basic","net_pay"])
        self.api.force_authenticate(user=self.reviewer)
        path=f"{self.root}{first.data['id']}/decision/"
        self.assertEqual(self.api.post(path,self.review,format="json").status_code,409)
        self.assertEqual(self.api.post(path,{**self.review,"action":"reject"},format="json").status_code,200)
        self.api.force_authenticate(user=self.requester)
        statutory=self.api.post(self.root,{**self.body,"kind":"statutory","channel":"none",
            "submission_id":str(uuid.uuid4())},format="json")
        self.assertEqual(statutory.status_code,201,statutory.data)
        self.api.force_authenticate(user=self.reviewer)
        path=f"{self.root}{statutory.data['id']}/decision/"
        self.assertEqual(self.api.post(path,self.review,format="json").status_code,200)
        self.assertEqual(self.api.post(path,{**self.review,"action":"revoke"},format="json").status_code,200)
        self.assertEqual(self.api.get(f"{self.root}{statutory.data['id']}/summary/").status_code,404)
