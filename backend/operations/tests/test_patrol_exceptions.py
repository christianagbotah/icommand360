from datetime import timedelta
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from operations.models import (
    AccessGrant, AuditEvent, Branch, Client, Employee, Incident, ControlRoomCase, ControlRoomEvent,
    Organisation, PatrolCheckpoint, PatrolException, PatrolRound,
    PatrolRoute, PatrolVisit, Region, Site,
)
from operations.patrol_exception_service import flag_visit, scan_overdue


class PatrolExceptionTests(TestCase):
    def setUp(self):
        # Isolate DRF rate-limit cache across cases without disabling production throttling.
        cache.clear()
        User = get_user_model()
        self.org = Organisation.objects.create(name="Security Example", slug="security-example")
        self.second_org = Organisation.objects.create(name="Another Security", slug="another-security")
        self.branch = Branch.objects.create(organisation=self.org, code="ACC", name="Accra")
        self.second_branch = Branch.objects.create(organisation=self.org, code="TAK", name="Takoradi")
        self.region = Region.objects.create(organisation=self.org, code="GAR", name="Greater Accra")
        client = Client.objects.create(organisation=self.org, branch=self.branch, name="Example Client")
        self.site = Site.objects.create(organisation=self.org, branch=self.branch, client=client,
                                        region=self.region, code="SEC-1", name="Example Site")
        self.manager = User.objects.create_user("test-patrol-manager", password="testing-only")
        self.sibling = User.objects.create_user("test-sibling-manager", password="testing-only")
        self.guard = User.objects.create_user("test-field-guard", password="testing-only")
        AccessGrant.objects.create(user=self.manager, organisation=self.org, branch=self.branch, role="operations")
        AccessGrant.objects.create(user=self.sibling, organisation=self.org, branch=self.second_branch, role="operations")
        AccessGrant.objects.create(user=self.guard, organisation=self.org, branch=self.branch, role="guard")
        self.officer = Employee.objects.create(organisation=self.org, branch=self.branch, user=self.guard,
            employee_number="EG1", first_name="Test", last_name="Guard", role="guard")
        self.route = PatrolRoute.objects.create(organisation=self.org, branch=self.branch, site=self.site,
            code="EX-ROUND", name="Exception patrol", created_by=self.manager)
        self.point = PatrolCheckpoint.objects.create(route=self.route, sequence=1, name="Entry check",
            code_hash=make_password("CODE_ONSITE"))
        self.now = timezone.now()
        self.round = PatrolRound.objects.create(route=self.route, officer=self.officer,
            scheduled_start=self.now-timedelta(days=1, hours=2),
            scheduled_end=self.now-timedelta(days=1), created_by=self.manager)
        self.api = APIClient()
        self.api.force_authenticate(user=self.manager)

    def scan(self):
        return scan_overdue(now=self.now)

    def test_missing_round_creates_one_idempotent_alert_and_audit(self):
        first=self.scan()
        second=self.scan()
        self.assertEqual(first["missed_round"],1)
        self.assertEqual(second["missed_round"],0)
        item=PatrolException.objects.get(round=self.round)
        self.assertEqual(item.kind,PatrolException.Kind.MISSED)
        self.assertEqual(item.status,PatrolException.Status.OPEN)
        self.assertEqual(AuditEvent.objects.filter(action="patrol_exception_opened").count(),1)

    def test_unfinished_round_creates_distinct_kind(self):
        self.round.status=PatrolRound.Status.IN_PROGRESS
        self.round.started_at=self.now-timedelta(days=1, hours=2)
        self.round.save()
        results=self.scan()
        self.assertEqual(results["incomplete_round"],1)
        self.assertEqual(PatrolException.objects.first().kind,PatrolException.Kind.INCOMPLETE)

    def test_completed_round_never_marked_missed(self):
        self.round.status=PatrolRound.Status.COMPLETED
        self.round.finished_at=self.now-timedelta(days=1)
        self.round.save()
        self.assertEqual(sum(self.scan().values()),0)

    def test_flagged_checkpoint_creates_review_item_without_code(self):
        visit=PatrolVisit.objects.create(round=self.round, checkpoint=self.point,
            officer=self.officer, note="Door latch loose", needs_attention=True)
        item=flag_visit(visit)
        self.assertEqual(flag_visit(visit).id,item.id)
        self.assertEqual(item.kind,PatrolException.Kind.CHECKPOINT)
        self.assertIn("Door latch loose",item.description)
        self.assertNotIn("CODE_ONSITE",item.description)
        self.assertEqual(PatrolException.objects.count(),1)

    def test_manager_sees_branch_alert_but_guard_and_sibling_do_not(self):
        self.scan()
        found=self.api.get("/api/v1/patrol/exceptions/")
        self.assertEqual(found.status_code,200)
        self.assertEqual(len(found.data["results"]),1)
        self.assertIn("patrol",found.data["results"][0]["route_name"].lower())
        self.api.force_authenticate(user=self.sibling)
        self.assertEqual(self.api.get("/api/v1/patrol/exceptions/").data["results"],[])
        self.api.force_authenticate(user=self.guard)
        self.assertEqual(self.api.get("/api/v1/patrol/exceptions/").data["results"],[])

    def test_review_requires_acknowledgment_and_proper_note(self):
        self.scan()
        item=PatrolException.objects.get()
        url=f"/api/v1/patrol/exceptions/{item.pk}/review/"
        self.assertEqual(self.api.post(url,{"action":"resolve","note":"Checked shift schedule."},format="json").status_code,409)
        self.assertEqual(self.api.post(url,{"action":"acknowledge","note":"short"},format="json").status_code,400)
        accepted=self.api.post(url,{"action":"acknowledge","note":"Supervisor reviewed the missing round."},format="json")
        self.assertEqual(accepted.status_code,200,accepted.data)
        self.assertEqual(self.api.post(url,{"action":"acknowledge","note":"Repeated review is not valid."},format="json").status_code,409)
        resolved=self.api.post(url,{"action":"resolve","note":"Guard contacted; follow-up logged."},format="json")
        self.assertEqual(resolved.status_code,200,resolved.data)
        item.refresh_from_db()
        self.assertEqual(item.status,PatrolException.Status.RESOLVED)
        self.assertEqual(self.api.get("/api/v1/patrol/exceptions/").data["results"],[])
        self.assertEqual(len(self.api.get("/api/v1/patrol/exceptions/?status=all").data["results"]),1)
        self.assertEqual(AuditEvent.objects.filter(action__startswith="patrol_exception_").count(),3)

    def test_another_branch_cannot_review_or_escalate(self):
        self.scan()
        item=PatrolException.objects.get()
        self.api.force_authenticate(user=self.sibling)
        self.assertEqual(self.api.post(f"/api/v1/patrol/exceptions/{item.id}/review/",
            {"action":"acknowledge","note":"Unauthorized cross-branch review."},format="json").status_code,404)
        self.assertEqual(self.api.post(f"/api/v1/patrol/exceptions/{item.id}/escalate/",
            {"note":"Unauthorized escalation attempt."},format="json").status_code,404)
        self.assertEqual(Incident.objects.count(),0)

    def test_officer_cannot_review_own_exception_even_if_promoted(self):
        self.scan()
        item=PatrolException.objects.get()
        AccessGrant.objects.filter(user=self.guard).update(role="operations")
        self.api.force_authenticate(user=self.guard)
        self.assertEqual(self.api.post(f"/api/v1/patrol/exceptions/{item.id}/review/",
            {"action":"acknowledge","note":"I reviewed my own patrol."},format="json").status_code,403)

    def test_escalation_creates_one_scoped_control_room_incident(self):
        self.scan()
        item=PatrolException.objects.get()
        url=f"/api/v1/patrol/exceptions/{item.pk}/escalate/"
        first=self.api.post(url,{"note":"Control room should verify whether the officer is safe."},format="json")
        self.assertEqual(first.status_code,201,first.data)
        item.refresh_from_db()
        self.assertIsNotNone(item.incident_id)
        incident=Incident.objects.get(pk=item.incident_id)
        self.assertEqual(incident.branch_id,self.branch.id)
        self.assertEqual(incident.site_id,self.site.id)
        self.assertEqual(incident.organisation_id,self.org.id)
        self.assertEqual(incident.severity,Incident.Severity.HIGH)
        self.assertIn("not independently verify physical presence",incident.description)
        second=self.api.post(url,{"note":"Should not duplicate the incident."},format="json")
        self.assertEqual(second.status_code,409)
        self.assertEqual(Incident.objects.count(),1)
        case=ControlRoomCase.objects.get(incident=incident)
        self.assertEqual(case.state,"queued")
        self.assertIsNone(case.assigned_to_id)
        self.assertEqual(ControlRoomEvent.objects.filter(case=case,action="opened").count(),1)
        self.assertEqual(first.data["case_id"],case.pk)

    def test_revoked_manager_has_no_exception_access(self):
        self.scan()
        AccessGrant.objects.filter(user=self.manager).delete()
        self.assertEqual(self.api.get("/api/v1/patrol/exceptions/").data["results"],[])
        item=PatrolException.objects.get()
        self.assertEqual(self.api.post(f"/api/v1/patrol/exceptions/{item.pk}/review/",
            {"action":"acknowledge","note":"Access was revoked beforehand."},format="json").status_code,404)

    def test_scan_does_not_reopen_reviewed_alert(self):
        self.scan()
        item=PatrolException.objects.get()
        item.status=PatrolException.Status.RESOLVED
        item.save()
        self.scan()
        item.refresh_from_db()
        self.assertEqual(item.status,PatrolException.Status.RESOLVED)
        self.assertEqual(PatrolException.objects.count(),1)

    def test_bounded_scan_skips_already_registered_older_rounds(self):
        later=PatrolRound.objects.create(route=self.route,officer=self.officer,
            scheduled_start=self.round.scheduled_start+timedelta(minutes=10),
            scheduled_end=self.round.scheduled_end+timedelta(minutes=10),created_by=self.manager)
        self.assertEqual(scan_overdue(now=self.now,batch_limit=1)["missed_round"],1)
        self.assertEqual(scan_overdue(now=self.now,batch_limit=1)["missed_round"],1)
        self.assertTrue(PatrolException.objects.filter(round=later).exists())
        self.assertEqual(scan_overdue(now=self.now,batch_limit=1)["missed_round"],0)

    def test_existing_legacy_incident_can_be_triaged_without_duplicate(self):
        self.scan()
        item=PatrolException.objects.get()
        incident=Incident.objects.create(organisation=self.org,branch=self.branch,site=self.site,
            reference="LEGACY-PATROL",title="Synthetic legacy incident",description="Synthetic test.",
            occurred_at=self.now,severity="medium",status="open")
        item.incident=incident;item.save(update_fields=["incident"])
        result=self.api.post(f"/api/v1/patrol/exceptions/{item.pk}/escalate/",{"note":"Review existing incident for internal coordination."},format="json")
        self.assertEqual(result.status_code,201,result.data)
        self.assertEqual(Incident.objects.count(),1)
        self.assertEqual(ControlRoomCase.objects.filter(incident=incident).count(),1)
        self.assertEqual(self.api.get("/api/v1/patrol/exceptions/").data["results"][0]["control_room_case"],result.data["case_id"])
        self.api.force_authenticate(user=self.sibling)
        self.assertEqual(self.api.get("/api/v1/patrol/exceptions/").data["total"],0)

    def test_exception_row_lock_targets_base_table_only(self):
        from pathlib import Path
        source=Path(__file__).resolve().parents[1].joinpath("patrol_exception_views.py").read_text()
        self.assertEqual(source.count('_permitted(request.user).select_for_update(of=("self",))'),2)
