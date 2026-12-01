import uuid
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from operations import models
from operations.control_room_reporting_views import GHANA


class PersonnelReferralTests(TestCase):
    def setUp(self):
        self.org=models.Organisation.objects.create(name="Synthetic referral",slug="synthetic-referral")
        self.branch=models.Branch.objects.get(organisation=self.org,is_head_office=True)
        self.sibling=models.Branch.objects.create(organisation=self.org,code="SIB",name="Sibling")
        U=get_user_model()
        self.author=U.objects.create_user("referral-author")
        self.hq=U.objects.create_user("referral-hq")
        self.other=U.objects.create_user("referral-sibling")
        self.executive=U.objects.create_user("referral-executive")
        self.worker=U.objects.create_user("referral-worker")
        for user,branch,role in ((self.author,self.branch,"hr"),(self.hq,None,"hr"),(self.other,self.sibling,"hr"),(self.executive,None,"executive")):
            models.AccessGrant.objects.create(organisation=self.org,user=user,branch=branch,role=role)
        self.e=models.Employee.objects.create(organisation=self.org,branch=self.branch,user=self.worker,
            employee_number="REF-001",first_name="Synthetic",last_name="Employee",role="guard")
        self.api=APIClient();self.api.force_authenticate(self.author)
        self.root="/api/v1/workforce/personnel-cases/"
        self.body={"employee":self.e.pk,"reference":"HR-SYNTHETIC-001","category":"other",
            "referred_on":timezone.localdate(timezone=GHANA).isoformat(),"submission_id":str(uuid.uuid4())}
    def create(self):
        r=self.api.post(self.root,self.body,format="json")
        self.assertEqual(r.status_code,201,r.data)
        return r.data["id"]
    def decision(self,pk,action="acknowledge",disposition="independent_process_required"):
        return self.api.post(f"{self.root}{pk}/review/",{"action":action,"disposition":disposition},format="json")
    def test_independent_hq_review_and_idempotency(self):
        pk=self.create()
        self.assertEqual(self.api.post(self.root,self.body,format="json").data["id"],pk)
        self.assertEqual(self.api.post(self.root,{**self.body,"category":"attendance"},format="json").status_code,409)
        self.assertEqual(self.decision(pk).status_code,403)
        for other in (self.other,self.executive):
            self.api.force_authenticate(other)
            self.assertEqual(self.api.get(self.root).data["total"],0)
            self.assertEqual(self.decision(pk).status_code,404)
        self.api.force_authenticate(self.hq)
        self.assertEqual(self.decision(pk).status_code,200)
        self.assertEqual(self.decision(pk).status_code,200)
        self.assertEqual(self.decision(pk,"return","incomplete").status_code,409)
        self.e.refresh_from_db()
        self.assertEqual(self.e.status,"active")
        self.assertTrue(self.e.user.is_active)
        self.assertEqual(models.Payslip.objects.count(),0)
        self.assertEqual(models.ShiftAssignment.objects.count(),0)
        self.assertEqual(models.AuditEvent.objects.filter(resource="PersonnelCaseReview").count(),2)
    def test_scope_change_and_revoked_author_require_return(self):
        pk=self.create()
        self.e.branch=self.sibling;self.e.save(update_fields=["branch"])
        self.assertEqual(self.api.get(self.root).data["total"],0)
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.get(self.root).data["total"],0)
        self.api.force_authenticate(self.hq)
        self.assertEqual(self.decision(pk).status_code,409)
        self.assertEqual(self.decision(pk,"return","scope_changed").status_code,200)
        self.assertEqual(models.PersonnelCaseReview.objects.get(pk=pk).state,"returned")
    def test_no_free_text_or_self_referral(self):
        self.assertEqual(self.api.post(self.root,{**self.body,"details":"Forbidden synthetic text"},format="json").status_code,400)
        models.AccessGrant.objects.create(organisation=self.org,user=self.worker,branch=self.branch,role="hr")
        self.api.force_authenticate(self.worker)
        self.assertEqual(self.api.post(self.root,self.body,format="json").status_code,404)
        self.assertEqual(models.PersonnelCaseReview.objects.count(),0)
    def test_revoked_author_cannot_be_acknowledged(self):
        pk=self.create()
        models.AccessGrant.objects.filter(user=self.author).delete()
        self.api.force_authenticate(self.hq)
        self.assertEqual(self.decision(pk).status_code,409)
        self.assertEqual(self.decision(pk,"return","incomplete").status_code,200)
