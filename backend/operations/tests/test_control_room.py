from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from operations.models import (
    AccessGrant, AuditEvent, Branch, Client, ControlRoomCase,
    ControlRoomEvent, Employee, Incident, Organisation, Region, Site,
)


class ControlRoomLifecycleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.org = Organisation.objects.create(name="Example Protection", slug="example-protection")
        cls.other_org = Organisation.objects.create(name="Another Company", slug="other-protection")
        cls.branch = Branch.objects.create(organisation=cls.org, code="ACC", name="Accra")
        cls.sibling = Branch.objects.create(organisation=cls.org, code="TAK", name="Takoradi")
        cls.region = Region.objects.create(organisation=cls.org, code="GA", name="Greater Accra")
        cls.client = Client.objects.create(organisation=cls.org, branch=cls.branch, name="Example Client")
        cls.site = Site.objects.create(organisation=cls.org, branch=cls.branch, client=cls.client,
            region=cls.region, code="MAIN", name="Main facility")
        cls.incident = Incident.objects.create(
            organisation=cls.org, branch=cls.branch, site=cls.site,
            reference="F-1001", title="Fictional access incident",
            description="Training incident, not real.", severity=Incident.Severity.HIGH,
            status=Incident.Status.OPEN, occurred_at=timezone.now()
        )
        cls.manager = User.objects.create_user("room-manager", password="testing-only")
        cls.sibling_manager = User.objects.create_user("sibling-manager", password="testing-only")
        cls.guard = User.objects.create_user("room-guard", password="testing-only")
        cls.executive = User.objects.create_user("hq-exec", password="testing-only")
        cls.responder_user = User.objects.create_user("example-responder", password="testing-only")
        AccessGrant.objects.create(user=cls.responder_user, organisation=cls.org,
                                   branch=cls.branch, role="supervisor")
        AccessGrant.objects.create(user=cls.manager, organisation=cls.org, branch=cls.branch, role="operations")
        AccessGrant.objects.create(user=cls.sibling_manager, organisation=cls.org, branch=cls.sibling, role="operations")
        AccessGrant.objects.create(user=cls.guard, organisation=cls.org, branch=cls.branch, role="guard")
        AccessGrant.objects.create(user=cls.executive, organisation=cls.org, role="executive")
        cls.responder = Employee.objects.create(
            organisation=cls.org, branch=cls.branch, first_name="Ama", last_name="Responder",
            role="supervisor", employee_number="S-1", status="active",
            user=cls.responder_user,
        )
        cls.other_responder = Employee.objects.create(
            organisation=cls.org, branch=cls.sibling, first_name="Kojo", last_name="Other",
            role="supervisor", employee_number="S-2", status="active"
        )

    def setUp(self):
        self.api=APIClient()
        self.api.force_authenticate(user=self.manager)

    def open(self, note="Control-room watch initiated on security report."):
        return self.api.post("/api/v1/control-room/cases/",{
            "incident": self.incident.pk, "note": note
        },format="json")

    def act(self, pk, action, note="Supervisor coordinating internal security response.", **kwargs):
        return self.api.post(f"/api/v1/control-room/cases/{pk}/action/",{
            "action": action, "note": note, **kwargs
        },format="json")

    def test_intake_and_timeline_are_audited(self):
        created=self.open()
        self.assertEqual(created.status_code,201,created.data)
        record=created.data["case"]
        self.assertEqual(record["state"],"queued")
        self.assertEqual(record["events"][0]["action"],"opened")
        self.assertEqual(record["branch"],self.branch.pk)
        self.assertEqual(self.open().status_code,409)
        self.assertEqual(ControlRoomCase.objects.count(),1)
        self.assertEqual(ControlRoomEvent.objects.count(),1)
        self.assertEqual(AuditEvent.objects.filter(action="control_room_opened").count(),1)

    def test_sequence_and_explanations_required(self):
        pk=self.open().data["case"]["id"]
        self.assertEqual(self.act(pk,"assign",assigned_to=self.responder.pk).status_code,409)
        self.assertEqual(self.act(pk,"acknowledge",note="short").status_code,400)
        self.assertEqual(self.act(pk,"acknowledge").status_code,200)
        self.assertEqual(self.act(pk,"acknowledge").status_code,409)
        self.assertEqual(self.act(pk,"start_response").status_code,409)
        self.assertEqual(self.act(pk,"assign",assigned_to=self.responder.pk).status_code,200)
        self.assertEqual(self.act(pk,"start_response").status_code,409)
        self.api.force_authenticate(user=self.responder_user)
        self.assertEqual(self.api.post(f"/api/v1/control-room/my-assignments/{pk}/decision/",{
            "action":"accept", "generation":1,
            "note":"I accept this fictional digital response assignment."
        },format="json").status_code,200)
        self.api.force_authenticate(user=self.manager)
        self.assertEqual(self.act(pk,"start_response").status_code,200)
        self.assertEqual(self.act(pk,"contain").status_code,200)
        self.assertEqual(self.act(pk,"close").status_code,200)
        self.assertEqual(self.act(pk,"note").status_code,409)
        case=ControlRoomCase.objects.get(pk=pk)
        self.assertEqual(case.state,ControlRoomCase.State.CLOSED)
        self.assertEqual(case.assigned_to_id,self.responder.pk)
        self.assertIsNotNone(case.acknowledged_at)
        self.assertIsNotNone(case.closed_at)
        self.assertEqual(ControlRoomEvent.objects.filter(case=case).count(),7)
        self.incident.refresh_from_db()
        self.assertEqual(self.incident.status,Incident.Status.OPEN)  # Incident workflow remains independent.

    def test_only_active_same_branch_responders_allowed(self):
        pk=self.open().data["case"]["id"]
        self.act(pk,"acknowledge")
        self.assertEqual(self.act(pk,"assign",assigned_to=self.other_responder.pk).status_code,404)
        self.assertEqual(self.act(pk,"assign",assigned_to=self.responder.pk).status_code,200)
        self.api.force_authenticate(user=self.responder_user)
        self.assertEqual(self.api.post(f"/api/v1/control-room/my-assignments/{pk}/decision/",{
            "action":"accept","generation":1,
            "note":"I acknowledge and accept the response assignment."
        },format="json").status_code,200)
        self.api.force_authenticate(user=self.manager)
        self.responder.status="suspended"
        self.responder.save()
        self.assertEqual(self.act(pk,"start_response").status_code,400)

    def test_another_branch_and_guard_cannot_manage(self):
        self.api.force_authenticate(user=self.sibling_manager)
        self.assertEqual(self.open().status_code,403)
        self.assertEqual(self.api.get("/api/v1/control-room/cases/").data["results"],[])
        self.api.force_authenticate(user=self.manager)
        pk=self.open().data["case"]["id"]
        self.api.force_authenticate(user=self.sibling_manager)
        self.assertEqual(self.act(pk,"acknowledge").status_code,404)
        self.api.force_authenticate(user=self.guard)
        self.assertEqual(self.api.get("/api/v1/control-room/cases/").data["results"],[])
        self.assertEqual(self.act(pk,"acknowledge").status_code,404)
        self.assertEqual(self.api.get("/api/v1/control-room/responders/",{
            "organisation":self.org.pk, "branch":self.branch.pk
        }).status_code,403)

    def test_hq_can_see_its_company_incident_cases(self):
        self.open()
        self.api.force_authenticate(user=self.executive)
        r=self.api.get("/api/v1/control-room/cases/",{"organisation":self.org.pk})
        self.assertEqual(r.status_code,200)
        self.assertEqual(len(r.data["results"]),1)
        self.assertEqual(r.data["results"][0]["branch_name"],"Accra")

    def test_revocation_immediately_hides_cases(self):
        pk=self.open().data["case"]["id"]
        AccessGrant.objects.filter(user=self.manager).delete()
        self.assertEqual(self.api.get("/api/v1/control-room/cases/").data["results"],[])
        self.assertEqual(self.act(pk,"acknowledge").status_code,404)

    def test_nonexistent_and_unresolved_only(self):
        self.assertEqual(self.api.post("/api/v1/control-room/cases/",{"incident":123,
            "note":"A documented response intake."},format="json").status_code,404)
        self.incident.status=Incident.Status.RESOLVED
        self.incident.save()
        self.assertEqual(self.open().status_code,409)
        self.incident.status=Incident.Status.OPEN
        self.incident.save()
        self.assertEqual(self.open(note="short").status_code,400)

    def test_responder_list_scoped_and_limited_to_control_and_supervisor(self):
        r=self.api.get("/api/v1/control-room/responders/",{
            "organisation":self.org.pk, "branch":self.branch.pk
        })
        self.assertEqual(r.status_code,200,r.data)
        self.assertEqual([x["id"] for x in r.data["results"]],[self.responder.pk])
        self.api.force_authenticate(user=self.sibling_manager)
        self.assertEqual(self.api.get("/api/v1/control-room/responders/",{
            "organisation":self.org.pk, "branch":self.branch.pk
        }).status_code,403)

    def test_status_filter_validation(self):
        self.open()
        self.assertEqual(len(self.api.get("/api/v1/control-room/cases/",{"status":"active"}).data["results"]),1)
        self.assertEqual(self.api.get("/api/v1/control-room/cases/",{"status":"bogus"}).status_code,400)

    def test_note_appended_without_status_change(self):
        pk=self.open().data["case"]["id"]
        r=self.act(pk,"note",note="Camera feeds checked and communications verified.")
        self.assertEqual(r.status_code,200,r.data)
        self.assertEqual(r.data["case"]["state"],"queued")
        self.assertEqual([e["action"] for e in r.data["case"]["events"]],["opened","note"])

    def test_capacity_conflict_preserves_second_case(self):
        first=self.open().data["case"]["id"]
        self.assertEqual(self.act(first,"acknowledge").status_code,200)
        self.assertEqual(self.act(first,"assign",assigned_to=self.responder.pk).status_code,200)
        another=Incident.objects.create(organisation=self.org,branch=self.branch,site=self.site,
            reference="SYNTHETIC-CAPACITY",title="Synthetic capacity check",description="Synthetic test only",
            occurred_at=timezone.now(),status="open",severity="high")
        second=self.api.post("/api/v1/control-room/cases/",{"incident":another.pk,
            "note":"Synthetic second response coordination record."},format="json").data["case"]["id"]
        self.assertEqual(self.act(second,"acknowledge").status_code,200)
        self.assertEqual(self.act(second,"assign",assigned_to=self.responder.pk).status_code,409)
        self.assertEqual(ControlRoomCase.objects.get(pk=second).state,"acknowledged")
        self.assertIsNone(ControlRoomCase.objects.get(pk=second).assigned_to_id)

    def test_malformed_incident_scope_hidden_from_candidates(self):
        foreign_region=Region.objects.create(organisation=self.other_org,code="OUT",name="Other region")
        foreign_branch=Branch.objects.create(organisation=self.other_org,code="OUT",name="Other branch")
        foreign_client=Client.objects.create(organisation=self.other_org,branch=foreign_branch,name="Other synthetic client")
        foreign_site=Site.objects.create(organisation=self.other_org,branch=foreign_branch,region=foreign_region,
            client=foreign_client,code="OUT",name="Other synthetic site")
        malformed=Incident.objects.create(organisation=self.org,branch=self.branch,site=foreign_site,
            reference="MALFORMED",title="Malformed imported incident",description="Synthetic malformed test",
            occurred_at=timezone.now(),status="open",severity="high")
        response=self.api.get("/api/v1/control-room/incident-candidates/")
        self.assertEqual(response.status_code,200,response.data)
        self.assertNotIn(malformed.pk,[r["id"] for r in response.data["results"]])
        self.assertEqual(self.api.post("/api/v1/control-room/cases/",{"incident":malformed.pk,
            "note":"Synthetic forbidden malformed incident."},format="json").status_code,403)
