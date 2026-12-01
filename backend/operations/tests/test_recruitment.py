import uuid
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.test import TestCase,override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from operations import models
from operations.control_room_reporting_views import GHANA


class RecruitmentTests(TestCase):
    def setUp(self):
        self.org=models.Organisation.objects.create(name="Synthetic recruitment",slug="synthetic-recruitment")
        self.branch=models.Branch.objects.get(organisation=self.org,is_head_office=True)
        self.sibling=models.Branch.objects.create(organisation=self.org,name="Sibling",code="SIB")
        U=get_user_model()
        self.hr=U.objects.create_user("recruit-author");self.hq=U.objects.create_user("recruit-reviewer")
        self.other=U.objects.create_user("recruit-sibling")
        for user,branch in ((self.hr,self.branch),(self.hq,None),(self.other,self.sibling)):
            models.AccessGrant.objects.create(organisation=self.org,user=user,branch=branch,role="hr")
        self.api=APIClient();self.api.force_authenticate(self.hr)
        self.root="/api/v1/workforce/recruitment/"
        self.today=timezone.localdate(timezone=GHANA)
        self.body={"branch":self.branch.pk,"reference":"APP-SYNTHETIC-001","employee_number":"REC-001","first_name":"Synthetic",
            "last_name":"Applicant","role":"guard","starts_on":self.today.isoformat(),
            "reason":"Synthetic recruitment application for independent review.","submission_id":str(uuid.uuid4())}
    def create(self,**kwargs):
        result=self.api.post(self.root,{**self.body,**kwargs},format="json")
        self.assertEqual(result.status_code,201,result.data)
        return result.data["id"]
    def decide(self,pk,action,**kwargs):
        return self.api.post(f"{self.root}{pk}/decision/",{"action":action,"note":"Independent synthetic recruitment decision.",**kwargs},format="json")

    @override_settings(IC_RECRUITMENT_ACTIVATION_ENABLED=True)
    def test_scope_approval_conversion_and_replay(self):
        pk=self.create()
        self.assertEqual(self.api.post(self.root,self.body,format="json").data["id"],pk)
        self.assertEqual(self.api.post(self.root,{**self.body,"first_name":"Changed"},format="json").status_code,409)
        self.assertEqual(self.decide(pk,"approve").status_code,403)
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.get(self.root).data["total"],0)
        self.assertEqual(self.decide(pk,"approve").status_code,404)
        self.api.force_authenticate(self.hq)
        self.assertEqual(self.decide(pk,"approve").status_code,200)
        self.assertEqual(models.Employee.objects.count(),0)
        result=self.decide(pk,"convert",onboarding_reference="HR-CHANGE-001")
        self.assertEqual(result.status_code,200,result.data)
        employee=models.Employee.objects.get(pk=result.data["employee"])
        self.assertEqual(employee.branch,self.branch)
        self.assertEqual(employee.employee_number,"REC-001")
        self.assertIsNone(employee.user_id)
        self.assertEqual(self.decide(pk,"convert",onboarding_reference="HR-CHANGE-001").status_code,200)
        self.assertEqual(models.Employee.objects.count(),1)
        self.assertEqual(models.AccessGrant.objects.count(),3)
        self.assertEqual(models.ShiftAssignment.objects.count(),0)
        self.assertEqual(models.Payslip.objects.count(),0)
        self.assertEqual(models.AuditEvent.objects.filter(resource="RecruitmentCase").count(),3)

    @override_settings(IC_RECRUITMENT_ACTIVATION_ENABLED=False)
    def test_default_off_and_withdrawal(self):
        pk=self.create()
        self.api.force_authenticate(self.hq)
        self.assertEqual(self.decide(pk,"approve").status_code,200)
        self.assertEqual(self.decide(pk,"convert",onboarding_reference="HR-CHANGE-001").status_code,409)
        self.assertEqual(self.decide(pk,"withdraw").status_code,200)
        self.assertEqual(models.Employee.objects.count(),0)
        self.api.force_authenticate(self.hr)
        new=self.create(reference="APP-SYNTHETIC-002",submission_id=str(uuid.uuid4()))
        self.assertNotEqual(new,pk)

    @override_settings(IC_RECRUITMENT_ACTIVATION_ENABLED=True)
    def test_revoked_author_and_future_start(self):
        pk=self.create(starts_on=(self.today+timedelta(days=2)).isoformat())
        self.api.force_authenticate(self.hq)
        self.assertEqual(self.decide(pk,"approve").status_code,200)
        self.assertEqual(self.decide(pk,"convert",onboarding_reference="HR-CHANGE-001").status_code,409)
        models.AccessGrant.objects.filter(user=self.hr).delete()
        self.assertEqual(self.decide(pk,"convert",onboarding_reference="HR-CHANGE-001").status_code,409)
        self.assertEqual(self.decide(pk,"withdraw").status_code,200)
        self.assertEqual(models.Employee.objects.count(),0)

    def test_number_collision_and_revoked_requester(self):
        pk=self.create()
        self.assertEqual(self.api.post(self.root,{**self.body,"reference":"APP-SYNTHETIC-002","submission_id":str(uuid.uuid4())},format="json").status_code,409)
        models.AccessGrant.objects.filter(user=self.hr).delete()
        self.api.force_authenticate(self.hq)
        self.assertEqual(self.decide(pk,"approve").status_code,409)
        self.assertEqual(self.decide(pk,"reject").status_code,200)
        self.assertEqual(models.Employee.objects.count(),0)


    @override_settings(IC_RECRUITMENT_ACTIVATION_ENABLED=True,IC_TENANT_PROVISIONING_LIMITS_ENABLED=True)
    def test_conversion_checks_company_employee_capacity_without_partial_write(self):
        models.Employee.objects.create(organisation=self.org,branch=self.branch,employee_number="EXISTING",
            first_name="Existing",last_name="Synthetic",role="guard")
        models.TenantPlanProposal.objects.create(organisation=self.org,submission_id=uuid.uuid4(),plan_code="synthetic-pilot",
            mode="trial",interval="none",amount=0,duration_days=30,branch_limit=2,employee_limit=1,account_limit=10,
            reason="Synthetic capacity check.",state="approved",requested_by=self.hr,reviewed_by=self.hq,
            reviewed_at=timezone.now(),effective_on=self.today,expires_on=self.today+timedelta(days=30))
        pk=self.create()
        self.api.force_authenticate(self.hq)
        self.assertEqual(self.decide(pk,"approve").status_code,200)
        self.assertEqual(self.decide(pk,"convert",onboarding_reference="HR-CHANGE-001").status_code,400)
        item=models.RecruitmentCase.objects.get(pk=pk)
        self.assertEqual(item.state,"approved")
        self.assertIsNone(item.employee_id)
        self.assertEqual(models.Employee.objects.count(),1)
