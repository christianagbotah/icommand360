from datetime import datetime,time,timedelta
import uuid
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

    def _approved_leave(self):
        self.api.force_authenticate(user=self.hr)
        start=self.today+timedelta(days=3)
        body={"employee":self.employee.pk,"starts_on":start.isoformat(),"ends_on":start.isoformat()}
        created=self.api.post(self.leave,body,format="json")
        self.assertEqual(created.status_code,201,created.data)
        pk=created.data["id"]
        self.api.force_authenticate(user=self.reviewer)
        result=self.api.post(f"{self.leave}{pk}/review/",{"action":"acknowledge",
            "note":"Independent future leave review."},format="json")
        self.assertEqual(result.status_code,200,result.data)
        self.api.force_authenticate(user=self.hr)
        return pk,start

    def test_leave_cancellation_keeps_roster_block_until_independent_approval(self):
        pk,start=self._approved_leave()
        row=StaffLeaveReview.objects.get(pk=pk)
        reviewed=(row.reviewed_by_id,row.reviewed_at,row.review_note)
        url=f"{self.leave}{pk}/cancellation/"
        payload={"action":"request","note":"Synthetic leave cancellation request.","submission_id":str(uuid.uuid4())}
        result=self.api.post(url,payload,format="json")
        self.assertEqual(result.status_code,201,result.data)
        self.assertTrue(self.api.post(url,payload,format="json").data["replayed"])
        self.assertEqual(self.api.post(url,{**payload,"submission_id":str(uuid.uuid4())},format="json").status_code,409)
        decision={"action":"approve","request_id":result.data["id"],"note":"Independent cancellation approval."}
        self.assertEqual(self.api.post(url,decision,format="json").status_code,403)
        self.api.force_authenticate(user=self.other)
        self.assertEqual(self.api.post(url,decision,format="json").status_code,404)
        duty=datetime.combine(start,time(hour=8),ZoneInfo("Africa/Accra"))
        shift=Shift.objects.create(organisation=self.org,branch=self.branch,site=self.site,
            starts_at=duty,ends_at=duty+timedelta(hours=8))
        self.api.force_authenticate(user=self.operations)
        self.assertEqual(self.api.post("/api/v1/shift-assignments/",{"shift":shift.pk,"employee":self.employee.pk},format="json").status_code,400)
        self.api.force_authenticate(user=self.reviewer)
        approved=self.api.post(url,decision,format="json")
        self.assertEqual(approved.status_code,200,approved.data)
        self.assertTrue(self.api.post(url,decision,format="json").data["replayed"])
        row.refresh_from_db()
        self.assertEqual(row.state,"cancelled")
        self.assertEqual((row.reviewed_by_id,row.reviewed_at,row.review_note),reviewed)
        self.assertEqual(ShiftAssignment.objects.count(),0)
        self.api.force_authenticate(user=self.operations)
        assigned=self.api.post("/api/v1/shift-assignments/",{"shift":shift.pk,"employee":self.employee.pk},format="json")
        self.assertEqual(assigned.status_code,201,assigned.data)

    def test_revoked_cancellation_author_can_be_rejected_but_not_approved(self):
        pk,_=self._approved_leave()
        url=f"{self.leave}{pk}/cancellation/"
        first=self.api.post(url,{"action":"request","note":"Synthetic cancellation request.","submission_id":str(uuid.uuid4())},format="json")
        self.assertEqual(first.status_code,201,first.data)
        AccessGrant.objects.filter(user=self.hr).delete()
        self.api.force_authenticate(user=self.reviewer)
        decision={"action":"approve","request_id":first.data["id"],"note":"Independent cancellation decision."}
        self.assertEqual(self.api.post(url,decision,format="json").status_code,409)
        self.assertEqual(self.api.post(url,{**decision,"action":"reject"},format="json").status_code,200)
        self.assertEqual(StaffLeaveReview.objects.get(pk=pk).state,"acknowledged")
        AccessGrant.objects.create(user=self.hr,organisation=self.org,branch=self.branch,role="hr")
        self.api.force_authenticate(user=self.hr)
        second=self.api.post(url,{"action":"request","note":"New synthetic cancellation request.","submission_id":str(uuid.uuid4())},format="json")
        self.assertEqual(second.status_code,201,second.data)
        self.assertNotEqual(first.data["id"],second.data["id"])

    def test_malformed_cancellation_scope_is_not_silently_ignored(self):
        pk,_=self._approved_leave()
        url=f"{self.leave}{pk}/cancellation/"
        body={"action":"request","note":"Synthetic cancellation request.","submission_id":str(uuid.uuid4())}
        result=self.api.post(url,body,format="json")
        self.assertEqual(result.status_code,201,result.data)
        audit=AuditEvent.objects.get(pk=result.data["id"])
        AuditEvent.objects.filter(pk=audit.pk).update(changes={**audit.changes,"branch_id":self.sibling.pk})
        listing=self.api.get(self.leave).data["results"]
        self.assertEqual(next(x for x in listing if x["id"]==pk)["cancellation"]["state"],"reconcile")
        self.assertEqual(self.api.post(url,{**body,"submission_id":str(uuid.uuid4())},format="json").status_code,409)
        self.api.force_authenticate(user=self.reviewer)
        self.assertEqual(self.api.post(url,{"action":"approve","request_id":audit.pk,
            "note":"Independent synthetic cancellation review."},format="json").status_code,409)
        self.assertEqual(StaffLeaveReview.objects.get(pk=pk).state,"acknowledged")


    def _reviewed_credential(self):
        self.api.force_authenticate(self.hr)
        response=self.api.post(self.credential,{"employee":self.employee.pk,"category":"licence","title":"Synthetic licence",
            "issuer":"Synthetic issuer","issued_on":(self.today-timedelta(days=60)).isoformat(),
            "expires_on":(self.today+timedelta(days=5)).isoformat()},format="json")
        self.assertEqual(response.status_code,201,response.data)
        pk=response.data["id"]
        self.api.force_authenticate(self.reviewer)
        self.assertEqual(self.api.post(f"{self.credential}{pk}/review/",{"action":"acknowledge",
            "note":"Independent metadata review only."},format="json").status_code,200)
        self.api.force_authenticate(self.hr)
        return pk

    def _renewal_body(self):
        return {"issued_on":self.today.isoformat(),"expires_on":(self.today+timedelta(days=365)).isoformat(),
            "submission_id":str(uuid.uuid4())}

    def test_credential_renewal_preserves_original_until_independent_acknowledgment(self):
        pk=self._reviewed_credential()
        old=StaffCredential.objects.get(pk=pk)
        body=self._renewal_body();url=f"{self.credential}{pk}/renewal/"
        r=self.api.post(url,body,format="json")
        self.assertEqual(r.status_code,201,r.data)
        new=r.data["id"]
        self.assertTrue(self.api.post(url,body,format="json").data["replayed"])
        self.assertEqual(self.api.post(url,{**body,"submission_id":str(uuid.uuid4())},format="json").status_code,409)
        self.assertEqual(self.api.get(self.credential+"?state=due_soon").data["total"],1)
        decision={"action":"acknowledge","note":"Independent renewed metadata review."}
        review=f"{self.credential}{new}/review/"
        self.assertEqual(self.api.post(review,decision,format="json").status_code,403)
        self.api.force_authenticate(self.other)
        self.assertEqual(self.api.post(url,body,format="json").status_code,404)
        self.assertEqual(self.api.post(review,decision,format="json").status_code,404)
        self.api.force_authenticate(self.reviewer)
        self.assertEqual(self.api.post(review,decision,format="json").status_code,200)
        old.refresh_from_db()
        self.assertEqual(old.state,"acknowledged")
        self.assertEqual(old.expires_on,self.today+timedelta(days=5))
        self.assertEqual(self.api.get(self.credential+"?state=expiring").data["total"],0)
        listing=self.api.get(self.credential+"?state=superseded").data
        self.assertEqual(listing["results"][0]["id"],pk)
        self.assertEqual(listing["summary"]["current"],1)
        self.assertEqual(listing["summary"]["superseded"],1)

    def test_credential_renewal_rejects_stale_source_and_allows_new_attempt(self):
        pk=self._reviewed_credential()
        body=self._renewal_body();url=f"{self.credential}{pk}/renewal/"
        first=self.api.post(url,body,format="json")
        self.assertEqual(first.status_code,201,first.data)
        StaffCredential.objects.filter(pk=pk).update(issuer="Changed synthetic issuer")
        self.api.force_authenticate(self.reviewer)
        review=f"{self.credential}{first.data['id']}/review/"
        decision={"action":"acknowledge","note":"Independent renewed metadata review."}
        self.assertEqual(self.api.post(review,decision,format="json").status_code,409)
        self.assertEqual(self.api.post(review,{**decision,"action":"reject"},format="json").status_code,200)
        self.api.force_authenticate(self.hr)
        second=self.api.post(url,self._renewal_body(),format="json")
        self.assertEqual(second.status_code,201,second.data)
        self.assertNotEqual(first.data["id"],second.data["id"])

    def test_credential_renewal_requires_later_valid_dates_and_independent_employee(self):
        pk=self._reviewed_credential()
        body=self._renewal_body();url=f"{self.credential}{pk}/renewal/"
        self.assertEqual(self.api.post(url,{**body,"expires_on":self.today.isoformat()},format="json").status_code,409)
        self.assertEqual(self.api.post(url,{**body,"issued_on":(self.today+timedelta(days=1)).isoformat()},format="json").status_code,409)
        self.employee.user=self.hr;self.employee.save(update_fields=["user"])
        self.assertEqual(self.api.post(url,body,format="json").status_code,403)
        self.assertEqual(StaffCredential.objects.count(),1)

    def test_malformed_renewal_does_not_suppress_original_expiry(self):
        pk=self._reviewed_credential()
        result=self.api.post(f"{self.credential}{pk}/renewal/",self._renewal_body(),format="json")
        self.assertEqual(result.status_code,201,result.data)
        StaffCredential.objects.filter(pk=result.data["id"]).update(state="acknowledged")
        listing=self.api.get(self.credential+"?state=due_soon").data
        self.assertEqual([x["id"] for x in listing["results"]],[pk])
        self.assertEqual(listing["summary"]["superseded"],0)
        self.assertFalse(listing["results"][0]["can_renew"])
