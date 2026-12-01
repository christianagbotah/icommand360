import uuid
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from operations import models


class StaffExitTests(TestCase):
    def setUp(self):
        self.org=models.Organisation.objects.create(name="Exit test",slug="exit-test")
        self.branch=models.Branch.objects.create(organisation=self.org,code="A",name="Test branch")
        self.sibling=models.Branch.objects.create(organisation=self.org,code="B",name="Sibling")
        U=get_user_model()
        self.hr=U.objects.create_user("exit-author")
        self.hq=U.objects.create_user("exit-hq")
        self.other=U.objects.create_user("exit-sibling")
        self.branch_reviewer=U.objects.create_user("exit-branch-review")
        self.worker=U.objects.create_user("exit-worker")
        for user,branch in [(self.hr,self.branch),(self.hq,None),(self.other,self.sibling),(self.branch_reviewer,self.branch)]:
            models.AccessGrant.objects.create(organisation=self.org,user=user,branch=branch,role="hr")
        self.employee=models.Employee.objects.create(organisation=self.org,branch=self.branch,employee_number="EXIT-1",
            first_name="Synthetic",last_name="Officer",role="guard",user=self.worker)
        self.api=APIClient()
        self.api.force_authenticate(self.hr)
        self.url=f"/api/v1/workforce/exit-readiness/{self.employee.pk}/"
        self.body={"action":"request","note":"Synthetic operational exit readiness assessment.","submission_id":str(uuid.uuid4())}

    def request_review(self):
        r=self.api.post(self.url,self.body,format="json")
        self.assertEqual(r.status_code,201,r.data)
        return r.data["pending_id"]

    def test_scoped_review_idempotent_and_no_employment_mutation(self):
        before=models.AuditEvent.objects.count()
        r=self.api.get(self.url)
        self.assertEqual(r.status_code,200,r.data)
        self.assertEqual(r.data["snapshot"]["problems"],[])
        self.assertEqual(models.AuditEvent.objects.count(),before)
        pk=self.request_review()
        self.assertEqual(self.api.post(self.url,self.body,format="json").data["pending_id"],pk)
        self.assertEqual(self.api.post(self.url,{**self.body,"submission_id":str(uuid.uuid4())},format="json").status_code,409)
        decision={"action":"approve","request_id":pk,"note":"Independent synthetic readiness review."}
        self.assertEqual(self.api.post(self.url,decision,format="json").status_code,403)
        self.api.force_authenticate(self.branch_reviewer)
        self.assertEqual(self.api.post(self.url,decision,format="json").status_code,403)
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.get(self.url).status_code,404)
        self.assertEqual(self.api.get("/api/v1/workforce/exit-staff/").data["total"],0)
        self.assertEqual(self.api.post(self.url,decision,format="json").status_code,404)
        self.api.force_authenticate(self.hq)
        r=self.api.post(self.url,decision,format="json")
        self.assertEqual(r.status_code,200,r.data)
        self.assertEqual(r.data["state"],"reviewed_today")
        self.assertTrue(r.data["external_approval_required"])
        self.assertEqual(self.api.post(self.url,decision,format="json").status_code,200)
        self.employee.refresh_from_db();self.worker.refresh_from_db()
        self.assertEqual(self.employee.status,"active")
        self.assertTrue(self.worker.is_active)
        self.assertEqual(models.AuditEvent.objects.filter(resource="StaffExitReadiness").count(),2)
        self.assertEqual(models.Payslip.objects.count(),0)

    def test_new_access_grant_makes_request_stale(self):
        pk=self.request_review()
        models.AccessGrant.objects.create(organisation=self.org,user=self.worker,branch=self.branch,role="guard")
        self.api.force_authenticate(self.hq)
        r=self.api.get(self.url)
        self.assertEqual(r.data["state"],"stale")
        self.assertFalse(r.data["can_approve"])
        decision={"action":"approve","request_id":pk,"note":"Independent synthetic readiness review."}
        self.assertEqual(self.api.post(self.url,decision,format="json").status_code,409)
        self.assertEqual(self.api.post(self.url,{**decision,"action":"reject"},format="json").status_code,200)
        self.assertTrue(models.AccessGrant.objects.filter(user=self.worker).exists())
        self.assertEqual(self.api.post(self.url,self.body,format="json").status_code,409)

    def test_pending_payroll_and_revoked_requester(self):
        pay=models.PayrollRun.objects.create(organisation=self.org,branch=self.branch,period_month=timezone.localdate().replace(day=1))
        slip=models.Payslip.objects.create(payroll_run=pay,employee=self.employee)
        self.assertIn("Reconcile recorded unsettled payroll with finance",self.api.get(self.url).data["snapshot"]["problems"])
        self.assertEqual(self.api.post(self.url,self.body,format="json").status_code,409)
        pay.status="paid";pay.save(update_fields=["status"])
        pk=self.request_review()
        models.AccessGrant.objects.filter(user=self.hr).delete()
        self.api.force_authenticate(self.hq)
        decision={"action":"approve","request_id":pk,"note":"Independent synthetic readiness review."}
        self.assertEqual(self.api.post(self.url,decision,format="json").status_code,409)
        self.assertEqual(self.api.post(self.url,{**decision,"action":"reject"},format="json").status_code,200)
        slip.refresh_from_db()
        self.assertEqual(slip.payroll_run.status,"paid")

    def test_malformed_review_fails_closed_and_self_request_is_denied(self):
        pk=self.request_review()
        event=models.AuditEvent.objects.get(pk=pk)
        models.AuditEvent.objects.filter(pk=pk).update(changes={**event.changes,"branch_id":self.sibling.pk})
        self.assertEqual(self.api.get(self.url).data["state"],"reconcile")
        self.assertEqual(self.api.post(self.url,self.body,format="json").status_code,409)
        models.AccessGrant.objects.create(organisation=self.org,user=self.worker,branch=self.branch,role="hr")
        self.api.force_authenticate(self.worker)
        self.assertEqual(self.api.post(self.url,self.body,format="json").status_code,403)
