from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from operations.control_room_alert_service import scan_slas
from operations.models import (
    AccessGrant, AuditEvent, Branch, Client, ControlRoomAlert,
    ControlRoomCase, ControlRoomInboxMessage, ControlRoomSlaPolicy,
    Employee, Incident, Organisation, Region, Site,
)


class ControlRoomSlaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.org = Organisation.objects.create(name="Training Services", slug="training-services")
        cls.other = Organisation.objects.create(name="Other Services", slug="other-services")
        cls.branch = Branch.objects.create(organisation=cls.org, code="ACC", name="Accra")
        cls.other_branch = Branch.objects.create(organisation=cls.org, code="TAK", name="Takoradi")
        cls.region = Region.objects.create(organisation=cls.org, code="GAR", name="Greater Accra")
        cls.client = Client.objects.create(organisation=cls.org, branch=cls.branch, name="Training Client")
        cls.site = Site.objects.create(organisation=cls.org, branch=cls.branch,
            client=cls.client, region=cls.region, code="POST", name="Guard Post")
        cls.manager = User.objects.create_user("sla-manager", password="testing-only")
        cls.executive = User.objects.create_user("sla-hq", password="testing-only")
        cls.sibling = User.objects.create_user("sla-sibling", password="testing-only")
        cls.supervisor = User.objects.create_user("sla-responder", password="testing-only")
        AccessGrant.objects.create(user=cls.manager, organisation=cls.org, branch=cls.branch, role="operations")
        AccessGrant.objects.create(user=cls.executive, organisation=cls.org, role="executive")
        AccessGrant.objects.create(user=cls.sibling, organisation=cls.org, branch=cls.other_branch, role="operations")
        AccessGrant.objects.create(user=cls.supervisor, organisation=cls.org, branch=cls.branch, role="supervisor")
        cls.responder = Employee.objects.create(
            organisation=cls.org, branch=cls.branch, user=cls.supervisor,
            employee_number="R01", first_name="Training", last_name="Responder",
            role=Employee.Role.SUPERVISOR, status=Employee.Status.ACTIVE,
        )
        cls.incident = Incident.objects.create(
            organisation=cls.org, branch=cls.branch, site=cls.site,
            reference="TR-001", title="Training alarm", description="Fictional incident",
            occurred_at=timezone.now(), severity=Incident.Severity.HIGH,
            status=Incident.Status.OPEN,
        )

    def setUp(self):
        self.api = APIClient()
        self.api.force_authenticate(user=self.manager)

    def create_case(self):
        result = self.api.post("/api/v1/control-room/cases/",{
            "incident":self.incident.pk,"note":"Fictional command-room watch case for workflow testing.",
        },format="json")
        self.assertEqual(result.status_code,201,result.data)
        return ControlRoomCase.objects.get(pk=result.data["case"]["id"])

    def action(self, item, verb, **kwargs):
        return self.api.post(f"/api/v1/control-room/cases/{item.pk}/action/",{
            "action":verb, "note":"Test manager documented this control-room action.",**kwargs,
        },format="json")

    def overdue(self, item):
        now = timezone.now()
        item.opened_at = now - timedelta(hours=2)
        item.ack_due_at = now - timedelta(minutes=110)
        item.response_due_at = now - timedelta(minutes=100)
        item.save(update_fields=["opened_at","ack_due_at","response_due_at"])
        return now

    def test_default_policy_and_scope(self):
        r=self.api.get("/api/v1/control-room/sla-policies/",{
            "organisation":self.org.pk,"branch":self.branch.pk
        })
        self.assertEqual(r.status_code,200,r.data)
        by_priority={x["severity"]:x for x in r.data["results"]}
        self.assertEqual(by_priority["high"]["acknowledge_minutes"],10)
        self.assertEqual(by_priority["high"]["response_minutes"],30)
        self.assertFalse(by_priority["high"]["custom"])
        self.api.force_authenticate(user=self.sibling)
        self.assertEqual(self.api.get("/api/v1/control-room/sla-policies/",{
            "organisation":self.org.pk,"branch":self.branch.pk
        }).status_code,403)

    def test_branch_policy_saved_and_future_only(self):
        first = self.create_case()
        expected_due = first.ack_due_at
        self.assertEqual(
            (first.ack_due_at - first.opened_at).total_seconds(),10*60
        )
        save=self.api.post("/api/v1/control-room/sla-policies/",{
            "organisation":self.org.pk,"branch":self.branch.pk,
            "severity":"high","acknowledge_minutes":3,"response_minutes":18,
        },format="json")
        self.assertEqual(save.status_code,200,save.data)
        first.refresh_from_db()
        self.assertEqual(first.ack_due_at,expected_due)
        self.assertEqual(ControlRoomSlaPolicy.objects.count(),1)
        self.assertEqual(AuditEvent.objects.filter(action="control_room_sla_policy_saved").count(),1)
        self.assertEqual(self.api.post("/api/v1/control-room/sla-policies/",{
            "organisation":self.org.pk,"branch":self.branch.pk,
            "severity":"high","acknowledge_minutes":25,"response_minutes":18,
        },format="json").status_code,400)
        self.api.force_authenticate(user=self.sibling)
        self.assertEqual(self.api.post("/api/v1/control-room/sla-policies/",{
            "organisation":self.org.pk,"branch":self.branch.pk,
            "severity":"high","acknowledge_minutes":2,"response_minutes":15,
        },format="json").status_code,403)

    def test_overdue_idempotent_alerts_and_private_notifications(self):
        item=self.create_case()
        now=self.overdue(item)
        first=scan_slas(now=now)
        second=scan_slas(now=now)
        self.assertEqual(first,{"ack_overdue":1,"response_overdue":1})
        self.assertEqual(second,{"ack_overdue":0,"response_overdue":0})
        self.assertEqual(ControlRoomAlert.objects.filter(case=item).count(),2)
        self.assertEqual(AuditEvent.objects.filter(action="control_room_sla_breached").count(),2)
        self.assertEqual(ControlRoomInboxMessage.objects.filter(recipient=self.manager).count(),2)
        self.assertEqual(ControlRoomInboxMessage.objects.filter(recipient=self.executive).count(),2)
        self.assertEqual(ControlRoomInboxMessage.objects.filter(recipient=self.sibling).count(),0)
        response=self.api.get("/api/v1/control-room/alerts/",{"organisation":self.org.pk})
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(len(response.data["results"]),2)

    def test_manager_ack_alert_and_branch_isolation(self):
        item=self.create_case()
        scan_slas(now=self.overdue(item))
        alert=ControlRoomAlert.objects.first()
        route=f"/api/v1/control-room/alerts/{alert.pk}/acknowledge/"
        self.api.force_authenticate(user=self.sibling)
        self.assertEqual(self.api.get("/api/v1/control-room/alerts/").data["results"],[])
        self.assertEqual(self.api.post(route,{},format="json").status_code,404)
        self.api.force_authenticate(user=self.manager)
        result=self.api.post(route,{},format="json")
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(self.api.post(route,{},format="json").status_code,409)
        self.assertTrue(ControlRoomAlert.objects.get(pk=alert.pk).acknowledged_at)

    def test_late_action_preserves_and_clears_breach(self):
        item=self.create_case()
        self.overdue(item)
        # No scanner yet: a late action itself must preserve the historical breach.
        ack=self.action(item,"acknowledge")
        self.assertEqual(ack.status_code,200,ack.data)
        a=ControlRoomAlert.objects.get(case=item,kind=ControlRoomAlert.Kind.ACK)
        self.assertIsNotNone(a.cleared_at)
        self.assertEqual(ControlRoomAlert.objects.filter(case=item).count(),2)
        self.assertEqual(self.action(item,"assign",assigned_to=self.responder.pk).status_code,200)
        self.api.force_authenticate(user=self.supervisor)
        self.assertEqual(self.api.post(
            f"/api/v1/control-room/my-assignments/{item.pk}/decision/",{
                "action":"accept", "generation":1,
                "note":"I accept this internal test assignment immediately."
            },format="json").status_code,200)
        self.api.force_authenticate(user=self.manager)
        self.assertEqual(self.action(item,"start_response").status_code,200)
        r=ControlRoomAlert.objects.get(case=item,kind=ControlRoomAlert.Kind.RESPONSE)
        self.assertIsNotNone(r.cleared_at)
        self.assertEqual(self.api.get("/api/v1/control-room/alerts/",{
            "status":"active"
        }).data["results"],[])
        self.assertEqual(len(self.api.get("/api/v1/control-room/alerts/",{
            "status":"all"
        }).data["results"]),2)

    def test_responder_assignment_in_app_inbox_and_read(self):
        item=self.create_case()
        self.assertEqual(self.action(item,"acknowledge").status_code,200)
        self.assertEqual(self.action(item,"assign",assigned_to=self.responder.pk).status_code,200)
        self.assertEqual(ControlRoomInboxMessage.objects.filter(recipient=self.supervisor).count(),1)
        self.api.force_authenticate(user=self.supervisor)
        inbox=self.api.get("/api/v1/control-room/my-messages/")
        self.assertEqual(inbox.status_code,200,inbox.data)
        self.assertEqual(inbox.data["unread"],1)
        self.assertIn("digital assignment",inbox.data["results"][0]["body"].lower())
        msg=inbox.data["results"][0]["id"]
        self.assertEqual(self.api.post(f"/api/v1/control-room/my-messages/{msg}/read/",{},format="json").status_code,200)
        self.assertEqual(self.api.get("/api/v1/control-room/my-messages/").data["unread"],0)
        self.api.force_authenticate(user=self.sibling)
        self.assertEqual(self.api.get("/api/v1/control-room/my-messages/").data["results"],[])
        self.assertEqual(self.api.post(f"/api/v1/control-room/my-messages/{msg}/read/",{},format="json").status_code,404)

    def test_revocation_hides_old_in_app_messages(self):
        item=self.create_case()
        scan_slas(now=self.overdue(item))
        self.assertEqual(self.api.get("/api/v1/control-room/my-messages/").data["unread"],2)
        AccessGrant.objects.filter(user=self.manager).delete()
        self.assertEqual(self.api.get("/api/v1/control-room/my-messages/").data["unread"],0)
        self.assertEqual(self.api.get("/api/v1/control-room/alerts/").data["results"],[])

    def test_no_role_no_alerts(self):
        item=self.create_case()
        scan_slas(now=self.overdue(item))
        self.api.force_authenticate(user=self.supervisor)
        # Supervisor is allowed branch manager role and sees alert queue.
        self.assertEqual(len(self.api.get("/api/v1/control-room/alerts/").data["results"]),2)
        self.api.force_authenticate(user=None)
        self.assertIn(self.api.get("/api/v1/control-room/alerts/").status_code,(401,403))

    def test_scan_command_idempotent(self):
        item=self.create_case()
        self.overdue(item)
        call_command("scan_control_room_slas","--days","30",verbosity=0)
        call_command("scan_control_room_slas","--days","30",verbosity=0)
        self.assertEqual(ControlRoomAlert.objects.filter(case=item).count(),2)
