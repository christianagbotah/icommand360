from datetime import datetime,time,timedelta
from zoneinfo import ZoneInfo
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from operations.models import AccessGrant,AuditEvent,Branch,Client,Employee,Organisation,Region,Shift,ShiftAssignment,Site,StaffCredential,StaffLeaveReview


class WorkforceReviewTests(TestCase):
    def setUp(self):
        self.org=Organisation.objects.create(name="HR training",slug="hr-training")
        self.branch=Branch.objects.create(organisation=self.org,name="Main",code="MAIN")
        self.sibling=Branch.objects.create(organisation=self.org,name="Sibling",code="SIB")
        region=Region.objects.create(organisation=self.org,name="Test region",code="TR")
        client=Client.objects.create(organisation=self.org,branch=self.branch,name="Synthetic client")
        self.site=Site.objects.create(organisation=self.org,branch=self.branch,client=client,region=region,name="Test gate",code="GATE")
        users=get_user_model()
        self.hr=users.objects.create_user("hr-author")
        self.reviewer=users.objects.create_user("hr-reviewer")
        self.other=users.objects.create_user("hr-sibling")
        self.operations=users.objects.create_user("hr-operations")
        for user,branch,role in [(self.hr,self.branch,"hr"),(self.reviewer,self.branch,"hr"),(self.other,self.sibling,"hr"),(self.operations,self.branch,"operations")]:
            AccessGrant.objects.create(user=user,organisation=self.org,branch=branch,role=role)
        self.employee=Employee.objects.create(organisation=self.org,branch=self.branch,employee_number="HR-01",first_name="Test",last_name="Officer",role="guard")
        self.today=timezone.localdate(timezone=ZoneInfo("Africa/Accra"))
        self.api=APIClient();self.api.force_authenticate(user=self.hr)
        self.credential="/api/v1/workforce/credentials/"
        self.leave="/api/v1/workforce/leave-reviews/"

    def test_metadata_independent_review_and_expiry(self):
        data={"employee":self.employee.pk,"category":"training","title":"Synthetic course","issuer":"Training provider",
            "issued_on":self.today.isoformat(),"expires_on":(self.today+timedelta(days=10)).isoformat()}
        created=self.api.post(self.credential,data,format="json")
        self.assertEqual(created.status_code,201,created.data)
        self.assertEqual(self.api.post(self.credential,data,format="json").status_code,409)
        url=f"{self.credential}{created.data['id']}/review/"
        decision={"action":"acknowledge","note":"Synthetic metadata reviewed, not a licence certificate."}
        self.assertEqual(self.api.post(url,decision,format="json").status_code,403)
        self.api.force_authenticate(user=self.other)
        self.assertEqual(self.api.get(self.credential).data["total"],0)
        self.assertEqual(self.api.post(url,decision,format="json").status_code,404)
        self.api.force_authenticate(user=self.reviewer)
        self.assertEqual(self.api.post(url,decision,format="json").status_code,200)
        self.assertEqual(self.api.get(self.credential+"?state=expiring").data["results"][0]["expiry"],"due_soon")
        self.assertFalse(AuditEvent.objects.get(action="staff_credential_reviewed").changes["licence_independently_certified"])
        self.api.force_authenticate(user=self.operations)
        self.assertEqual(self.api.get(self.credential).data["total"],0)

    def test_leave_approval_requires_roster_clearance_and_prevents_new_overlap(self):
        start=self.today+timedelta(days=2);end=start+timedelta(days=2)
        body={"employee":self.employee.pk,"starts_on":start.isoformat(),"ends_on":end.isoformat()}
        created=self.api.post(self.leave,body,format="json")
        self.assertEqual(created.status_code,201,created.data)
        self.assertEqual(self.api.post(self.leave,body,format="json").status_code,409)
        url=f"{self.leave}{created.data['id']}/review/"
        decision={"action":"acknowledge","note":"Synthetic future leave review without payroll effects."}
        self.assertEqual(self.api.post(url,decision,format="json").status_code,403)
        duty=datetime.combine(start,time(hour=8),ZoneInfo("Africa/Accra"))
        shift=Shift.objects.create(organisation=self.org,branch=self.branch,site=self.site,
            starts_at=duty,ends_at=duty+timedelta(hours=8))
        assignment=ShiftAssignment.objects.create(shift=shift,employee=self.employee)
        self.api.force_authenticate(user=self.reviewer)
        self.assertEqual(self.api.post(url,decision,format="json").status_code,409)
        assignment.delete()
        self.assertEqual(self.api.post(url,decision,format="json").status_code,200)
        self.employee.refresh_from_db()
        self.assertEqual(self.employee.status,"active")
        self.api.force_authenticate(user=self.operations)
        result=self.api.post("/api/v1/shift-assignments/",{"shift":shift.pk,"employee":self.employee.pk},format="json")
        self.assertEqual(result.status_code,400,result.data)
        self.assertEqual(ShiftAssignment.objects.count(),0)

    def test_revoked_requester_authority_blocks_acknowledgment_not_rejection(self):
        credential=self.api.post(self.credential,{"employee":self.employee.pk,"category":"training",
            "title":"Synthetic course","issuer":"Training provider","issued_on":self.today.isoformat()},format="json")
        self.assertEqual(credential.status_code,201,credential.data)
        date=(self.today+timedelta(days=2)).isoformat()
        leave=self.api.post(self.leave,{"employee":self.employee.pk,"starts_on":date,"ends_on":date},format="json")
        self.assertEqual(leave.status_code,201,leave.data)
        AccessGrant.objects.filter(user=self.hr).delete()
        self.api.force_authenticate(user=self.reviewer)
        for path in (f"{self.credential}{credential.data['id']}/review/",f"{self.leave}{leave.data['id']}/review/"):
            decision={"action":"acknowledge","note":"Independent synthetic review of the pending request."}
            self.assertEqual(self.api.post(path,decision,format="json").status_code,409)
            self.assertEqual(self.api.post(path,{**decision,"action":"reject"},format="json").status_code,200)
        self.assertEqual(StaffCredential.objects.get(pk=credential.data["id"]).state,"rejected")
        self.assertEqual(StaffLeaveReview.objects.get(pk=leave.data["id"]).state,"rejected")
