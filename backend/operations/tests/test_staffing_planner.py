"""Synthetic contract-linked targets and roster warning regressions."""
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from operations.models import AccessGrant, AuditEvent, Branch, Client, Contract, Deployment, Employee, Organisation, Region, Shift, ShiftAssignment, ShiftStaffingTarget, Site


class StaffingPlannerTests(TestCase):
    def setUp(self):
        self.org=Organisation.objects.create(name="Staffing test",slug="staffing-test")
        self.branch=Branch.objects.create(organisation=self.org,name="Main",code="MAIN")
        self.sibling=Branch.objects.create(organisation=self.org,name="Sibling",code="SIB")
        region=Region.objects.create(organisation=self.org,name="Test region",code="TR")
        client=Client.objects.create(organisation=self.org,branch=self.branch,name="Synthetic client")
        self.site=Site.objects.create(organisation=self.org,branch=self.branch,region=region,client=client,name="Gate",code="GATE",required_headcount=9)
        self.other_site=Site.objects.create(organisation=self.org,branch=self.branch,region=region,client=client,name="Other gate",code="OTHER")
        now=timezone.now()
        self.shift=Shift.objects.create(organisation=self.org,branch=self.branch,site=self.site,starts_at=now+timedelta(hours=2),ends_at=now+timedelta(hours=6))
        self.contract=Contract.objects.create(organisation=self.org,branch=self.branch,client=client,contract_number="TEST-01",title="Synthetic contract",starts_on=timezone.localdate()-timedelta(days=1),ends_on=timezone.localdate()+timedelta(days=30),status="active")
        users=get_user_model()
        self.manager=users.objects.create_user("staffing-manager")
        self.outsider=users.objects.create_user("staffing-sibling")
        self.supervisor=users.objects.create_user("staffing-supervisor")
        for user,branch,role in [(self.manager,self.branch,"operations"),(self.outsider,self.sibling,"operations"),(self.supervisor,self.branch,"supervisor")]:
            AccessGrant.objects.create(user=user,organisation=self.org,branch=branch,role=role)
        self.officer=Employee.objects.create(organisation=self.org,branch=self.branch,employee_number="G01",first_name="Test",last_name="Officer",role="guard")
        Deployment.objects.create(organisation=self.org,branch=self.branch,site=self.site,employee=self.officer,contract=self.contract,starts_on=timezone.localdate(),status="active")
        self.assignment=ShiftAssignment.objects.create(shift=self.shift,employee=self.officer)
        self.api=APIClient();self.api.force_authenticate(user=self.manager)
        self.path=f"/api/v1/staffing/shifts/{self.shift.pk}/target/"
        self.body={"contract":self.contract.pk,"required_guards":3,"revision":0,"reason":"Synthetic approved staffing target for this shift."}

    def planner(self):
        return self.api.get("/api/v1/staffing/planner/")

    def test_contract_target_is_explicit_revisioned_and_scoped(self):
        result=self.planner()
        self.assertEqual(result.status_code,200,result.data)
        row=result.data["results"][0]
        self.assertIsNone(row["required_guards"])
        self.assertIsNone(row["vacancies"])
        self.assertEqual(row["site_planning_headcount"],9)
        self.assertEqual(row["eligible_scheduled_guards"],1)
        saved=self.api.post(self.path,self.body,format="json")
        self.assertEqual(saved.status_code,200,saved.data)
        self.assertEqual(self.api.post(self.path,self.body,format="json").status_code,409)
        self.assertEqual(self.planner().data["results"][0]["vacancies"],2)
        self.assertEqual(AuditEvent.objects.filter(action="shift_staffing_target_set").count(),1)
        self.api.force_authenticate(user=self.outsider)
        self.assertEqual(self.planner().data["total"],0)
        self.assertEqual(self.api.post(self.path,self.body,format="json").status_code,404)
        self.api.force_authenticate(user=self.supervisor)
        self.assertFalse(self.planner().data["results"][0]["can_edit"])
        self.assertEqual(self.api.post(self.path,self.body,format="json").status_code,404)

    def test_overlap_and_inactive_officer_are_warnings_not_absence(self):
        self.assertEqual(self.api.post(self.path,self.body,format="json").status_code,200)
        other=Shift.objects.create(organisation=self.org,branch=self.branch,site=self.other_site,
            starts_at=self.shift.starts_at+timedelta(minutes=15),ends_at=self.shift.ends_at+timedelta(minutes=15))
        ShiftAssignment.objects.create(shift=other,employee=self.officer)
        self.officer.status="leave";self.officer.save(update_fields=["status"])
        row=next(x for x in self.planner().data["results"] if x["shift"]==self.shift.pk)
        self.assertEqual(row["eligible_scheduled_guards"],0)
        self.assertEqual(row["vacancies"],3)
        self.assertIn("overlapping_shift",row["conflicts"][0]["reasons"])
        self.assertIn("not_active",row["conflicts"][0]["reasons"])
        self.assignment.refresh_from_db()
        self.assertEqual(self.assignment.attendance,"scheduled")
        self.assertEqual(ShiftAssignment.objects.count(),2)

    def test_expired_contract_cannot_create_or_claim_valid_target(self):
        self.assertEqual(self.api.post(self.path,self.body,format="json").status_code,200)
        self.contract.status="expired";self.contract.save(update_fields=["status"])
        row=self.planner().data["results"][0]
        self.assertEqual(row["target_status"],"invalid_contract")
        self.assertIsNone(row["vacancies"])
        self.assertEqual(self.api.post(self.path,{**self.body,"revision":1},format="json").status_code,400)
        self.assertEqual(ShiftStaffingTarget.objects.count(),1)

    def test_generic_roster_writes_reject_overlapping_duty_and_direct_transfer(self):
        other=Shift.objects.create(organisation=self.org,branch=self.branch,site=self.other_site,
            starts_at=self.shift.starts_at+timedelta(minutes=10),ends_at=self.shift.ends_at+timedelta(minutes=10))
        result=self.api.post("/api/v1/shift-assignments/",{"shift":other.pk,"employee":self.officer.pk},format="json")
        self.assertEqual(result.status_code,400,result.data)
        result=self.api.patch(f"/api/v1/shift-assignments/{self.assignment.pk}/",{"shift":other.pk},format="json")
        self.assertEqual(result.status_code,400,result.data)
        result=self.api.patch(f"/api/v1/shifts/{self.shift.pk}/",{"ends_at":(self.shift.ends_at+timedelta(hours=1)).isoformat()},format="json")
        self.assertEqual(result.status_code,400,result.data)
        self.assignment.refresh_from_db()
        self.assertEqual(self.assignment.shift_id,self.shift.pk)
        self.assertEqual(ShiftAssignment.objects.count(),1)

    def test_adjacent_nonoverlapping_duty_can_be_assigned(self):
        other=Shift.objects.create(organisation=self.org,branch=self.branch,site=self.other_site,
            starts_at=self.shift.ends_at,ends_at=self.shift.ends_at+timedelta(hours=1))
        result=self.api.post("/api/v1/shift-assignments/",{"shift":other.pk,"employee":self.officer.pk},format="json")
        self.assertEqual(result.status_code,201,result.data)
        self.assertEqual(ShiftAssignment.objects.count(),2)

    def test_roster_cannot_fabricate_or_delete_attendance(self):
        path=f"/api/v1/shift-assignments/{self.assignment.pk}/"
        self.assertEqual(self.api.patch(path,{"attendance":"present","check_in":timezone.now().isoformat()},format="json").status_code,400)
        self.assertEqual(self.api.delete(f"/api/v1/shifts/{self.shift.pk}/").status_code,400)
        other=Shift.objects.create(organisation=self.org,branch=self.branch,site=self.other_site,
            starts_at=self.shift.ends_at,ends_at=self.shift.ends_at+timedelta(hours=1))
        body={"shift":other.pk,"employee":self.officer.pk,"attendance":"present","check_in":timezone.now().isoformat()}
        self.assertEqual(self.api.post("/api/v1/shift-assignments/",body,format="json").status_code,400)
        self.assignment.check_in=timezone.now();self.assignment.attendance="present"
        self.assignment.save(update_fields=["check_in","attendance"])
        self.assertEqual(self.api.delete(path).status_code,400)
        self.assignment.refresh_from_db()
        self.assertEqual(self.assignment.attendance,"present")
        self.assertIsNotNone(self.assignment.check_in)
        clean=self.api.post("/api/v1/shift-assignments/",{"shift":other.pk,"employee":self.officer.pk},format="json")
        self.assertEqual(clean.status_code,201,clean.data)
        self.assertEqual(self.api.delete(f"/api/v1/shift-assignments/{clean.data['id']}/").status_code,204)

    def test_midnight_end_is_exclusive_and_matching_contract_required(self):
        from datetime import datetime,time
        from zoneinfo import ZoneInfo
        ghana=ZoneInfo("Africa/Accra")
        day=timezone.localdate()+timedelta(days=2)
        midnight=datetime.combine(day+timedelta(days=1),time.min,tzinfo=ghana)
        ShiftAssignment.objects.filter(pk=self.assignment.pk).delete()
        self.shift.starts_at=midnight-timedelta(hours=4);self.shift.ends_at=midnight
        self.shift.save()
        self.contract.ends_on=day;self.contract.save(update_fields=["ends_on"])
        self.assignment=ShiftAssignment.objects.create(shift=self.shift,employee=self.officer)
        self.assertEqual(self.api.post(self.path,self.body,format="json").status_code,200)
        self.assertEqual(self.planner().data["results"][0]["eligible_scheduled_guards"],1)
        other=Contract.objects.create(organisation=self.org,branch=self.branch,client=self.site.client,
            contract_number="TEST-OTHER",title="Other synthetic contract",starts_on=day,ends_on=day,status="active")
        Deployment.objects.filter(employee=self.officer).update(contract=other)
        row=self.planner().data["results"][0]
        self.assertEqual(row["eligible_scheduled_guards"],0)
        self.assertIn("no_matching_deployment",row["conflicts"][0]["reasons"])
