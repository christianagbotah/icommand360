"""Three-party shift handover safety, audit, scope and state-machine acceptance."""
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from operations.models import (
    AccessGrant, AuditEvent, Branch, Client, Employee, Incident, Organisation,
    Region, Shift, ShiftAssignment, ShiftHandover, ShiftHandoverFollowupPolicy, Site,
)


class ShiftHandoverTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.org = Organisation.objects.create(name="Handover Security", slug="handover-security")
        self.other_org = Organisation.objects.create(name="Another Company", slug="another-handover")
        self.branch = Branch.objects.create(organisation=self.org, code="ACC", name="Accra")
        self.sibling_branch = Branch.objects.create(organisation=self.org, code="TKD", name="Takoradi")
        self.region = Region.objects.create(organisation=self.org, code="GA", name="Greater Accra")
        self.client = Client.objects.create(organisation=self.org, branch=self.branch, name="Company")
        self.site = Site.objects.create(organisation=self.org, branch=self.branch,
                                        client=self.client, region=self.region, code="POST1", name="Main Gate")
        sibling_client = Client.objects.create(organisation=self.org, branch=self.sibling_branch, name="Second Client")
        sibling_site = Site.objects.create(organisation=self.org, branch=self.sibling_branch,
                                          client=sibling_client, region=self.region, code="POST2", name="Private Gate")
        self.outgoing_user = User.objects.create_user("outgoing-guard", password="test-only")
        self.incoming_user = User.objects.create_user("incoming-guard", password="test-only")
        self.manager = User.objects.create_user("shift-supervisor", password="test-only")
        self.sibling_manager = User.objects.create_user("sibling-supervisor", password="test-only")
        self.hq = User.objects.create_user("corporate-operations", password="test-only")
        self.fake_manager = User.objects.create_user("site-scoped-supervisor", password="test-only")
        self.bad_guard = User.objects.create_user("wrong-guard", password="test-only")
        self.outgoing_employee = Employee.objects.create(
            organisation=self.org, branch=self.branch, user=self.outgoing_user,
            employee_number="HAND-O", first_name="Grace", last_name="Outgoing", role="guard")
        self.incoming_employee = Employee.objects.create(
            organisation=self.org, branch=self.branch, user=self.incoming_user,
            employee_number="HAND-I", first_name="Kofi", last_name="Incoming", role="guard")
        self.sibling_employee = Employee.objects.create(
            organisation=self.org, branch=self.sibling_branch, user=self.bad_guard,
            employee_number="HAND-B", first_name="Other", last_name="Guard", role="guard")
        for user, branch, role in (
            (self.outgoing_user, self.branch, "guard"),
            (self.incoming_user, self.branch, "guard"),
            (self.bad_guard, self.sibling_branch, "guard"),
            (self.manager, self.branch, "supervisor"),
            (self.sibling_manager, self.sibling_branch, "supervisor"),
        ):
            AccessGrant.objects.create(user=user, organisation=self.org, branch=branch, role=role)
        AccessGrant.objects.create(user=self.hq, organisation=self.org, role="operations")
        AccessGrant.objects.create(user=self.fake_manager, organisation=self.org,
                                   site=self.site, role="supervisor")
        now = timezone.now()
        self.out_shift = Shift.objects.create(
            organisation=self.org, branch=self.branch, site=self.site,
            starts_at=now-timedelta(hours=9), ends_at=now-timedelta(minutes=30))
        self.in_shift = Shift.objects.create(
            organisation=self.org, branch=self.branch, site=self.site,
            starts_at=now-timedelta(hours=1), ends_at=now+timedelta(hours=7))
        self.outgoing = ShiftAssignment.objects.create(shift=self.out_shift, employee=self.outgoing_employee)
        self.incoming = ShiftAssignment.objects.create(shift=self.in_shift, employee=self.incoming_employee)
        sibling_shift = Shift.objects.create(
            organisation=self.org, branch=self.sibling_branch, site=sibling_site,
            starts_at=now-timedelta(hours=1), ends_at=now+timedelta(hours=7))
        self.sibling_assignment = ShiftAssignment.objects.create(
            shift=sibling_shift, employee=self.sibling_employee)
        Incident.objects.create(
            organisation=self.org, branch=self.branch, site=self.site,
            reference="UNRESOLVED-001", title="Fence alarm investigation",
            description="Operator is reviewing the north boundary.",
            occurred_at=now-timedelta(minutes=80), severity="high", status="investigating")
        Incident.objects.create(
            organisation=self.org, branch=self.branch, site=self.site,
            reference="CLOSED-002", title="Resolved perimeter case",
            description="Closed earlier.", occurred_at=now-timedelta(days=2),
            severity="low", status="closed")
        self.api = APIClient()
        self.api.force_authenticate(user=self.outgoing_user)

    def body(self, **overrides):
        payload = {
            "outgoing_assignment_id": self.outgoing.pk,
            "incoming_assignment_id": self.incoming.pk,
            "outgoing_summary": "All gates secured, but a north fence alarm needs follow-up.",
            "incident_notes": "The night control room has been informed.",
            "equipment_manifest": [
                {"name": "Site radio", "quantity": 2, "condition": "good", "note": "Charged"},
                {"name": "Torch", "quantity": 1, "condition": "worn", "note": "Battery low"},
            ],
        }
        payload.update(overrides)
        return payload

    def create(self, **overrides):
        return self.api.post("/api/v1/shift-handovers/", self.body(**overrides), format="json")

    def act(self, pk, action="acknowledge", note="I have checked the written handover and will follow up on open items."):
        return self.api.post(f"/api/v1/shift-handovers/{pk}/action/",
                             {"action": action, "note": note}, format="json")

    def make(self):
        response = self.create()
        self.assertEqual(response.status_code, 201, response.data)
        return ShiftHandover.objects.get()

    def test_officer_can_submit_only_own_site_pair_with_incident_snapshot_and_audit(self):
        r = self.api.get("/api/v1/shift-handovers/candidates/")
        self.assertEqual(r.status_code, 200, r.data)
        row = next(x for x in r.data["results"] if x["id"] == self.outgoing.pk)
        self.assertEqual([x["id"] for x in row["incoming"]], [self.incoming.pk])
        h = self.make()
        self.assertEqual(h.status, "pending_receiver")
        self.assertEqual(len(h.equipment_manifest), 2)
        self.assertEqual(len(h.incident_snapshot), 1)
        self.assertEqual(h.incident_snapshot[0]["reference"], "UNRESOLVED-001")
        self.assertEqual(self.outgoing.attendance, "scheduled")
        self.assertEqual(self.outgoing.check_in, None)
        self.assertEqual(AuditEvent.objects.filter(action="shift_handover_initiated").count(), 1)
        self.assertEqual(self.create().status_code, 409)

    def test_empty_incident_snapshot_and_optional_equipment_are_valid(self):
        # Valid sites frequently have no active incidents or special
        # equipment to declare. Do not reject an otherwise valid handover.
        Incident.objects.filter(site=self.site).update(status="closed")
        response = self.create(equipment_manifest=[], incident_notes="")
        self.assertEqual(response.status_code, 201, response.data)
        handover = ShiftHandover.objects.get()
        self.assertEqual(handover.incident_snapshot, [])
        self.assertEqual(handover.equipment_manifest, [])
        self.assertEqual(handover.incident_notes, "")

    def test_receiver_countersigns_then_separate_supervisor_approves_without_side_effects(self):
        h = self.make()
        self.api.force_authenticate(user=self.manager)
        self.assertEqual(self.act(h.pk, action="approve").status_code, 409)
        self.api.force_authenticate(user=self.incoming_user)
        r = self.act(h.pk)
        self.assertEqual(r.status_code, 200, r.data)
        h.refresh_from_db()
        self.assertEqual(h.status, "pending_supervisor")
        self.assertEqual(h.receiver_id, self.incoming_user.pk)
        self.assertIsNotNone(h.received_at)
        self.assertEqual(self.act(h.pk).status_code, 409)
        self.api.force_authenticate(user=self.manager)
        r = self.act(h.pk, action="approve", note="I independently reviewed the control log and signed duty register.")
        self.assertEqual(r.status_code, 200, r.data)
        h.refresh_from_db()
        self.assertEqual(h.status, "approved")
        self.assertEqual(h.reviewed_by_id, self.manager.pk)
        self.assertEqual(self.act(h.pk, action="approve").status_code, 409)
        self.outgoing.refresh_from_db()
        self.assertEqual(self.outgoing.attendance, "scheduled")
        self.assertEqual(Incident.objects.get(reference="UNRESOLVED-001").status, "investigating")
        self.assertEqual(AuditEvent.objects.filter(resource_id=str(h.pk),resource="shift_handover").count(), 3)

    def test_incoming_officer_can_reject_but_cannot_approve_own_handover(self):
        h = self.make()
        self.api.force_authenticate(user=self.incoming_user)
        AccessGrant.objects.create(user=self.incoming_user, organisation=self.org,
                                   branch=self.branch, role="supervisor")
        self.assertEqual(self.act(h.pk, action="approve").status_code, 403)
        response = self.act(h.pk, action="reject_receiver", note="The declared equipment was not available at the gate.")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(ShiftHandover.objects.get(pk=h.pk).status, "rejected")
        self.assertEqual(self.act(h.pk).status_code, 409)

    def test_independent_officer_cannot_self_approve_after_getting_supervisor_grant(self):
        h = self.make()
        self.api.force_authenticate(user=self.incoming_user)
        self.assertEqual(self.act(h.pk).status_code, 200)
        AccessGrant.objects.create(user=self.outgoing_user, organisation=self.org,
                                   branch=self.branch, role="supervisor")
        self.api.force_authenticate(user=self.outgoing_user)
        # A requester cannot become an independent reviewer later by
        # adding a role. Hide this out-of-scope decision as 404.
        self.assertEqual(self.act(h.pk, action="approve").status_code, 404)

    def test_cross_branch_and_site_scoped_review_are_hidden(self):
        h = self.make()
        self.api.force_authenticate(user=self.sibling_manager)
        r = self.api.get("/api/v1/shift-handovers/")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["total"], 0)
        self.assertEqual(r.data["summary"]["all"], 0)
        self.assertEqual(self.act(h.pk, action="approve").status_code, 404)
        self.api.force_authenticate(user=self.fake_manager)
        self.assertEqual(self.act(h.pk, action="approve").status_code, 404)
        self.assertEqual(self.api.get("/api/v1/shift-handovers/").data["results"], [])
        self.api.force_authenticate(user=self.bad_guard)
        self.assertEqual(self.create().status_code, 404)
        self.assertEqual(self.create(outgoing_assignment_id=self.sibling_assignment.pk,
                                     incoming_assignment_id=self.incoming.pk).status_code, 400)

    def test_duty_pair_and_payload_restrictions(self):
        self.assertEqual(self.create(incoming_assignment_id=self.outgoing.pk).status_code, 400)
        self.assertEqual(self.create(outgoing_summary="short").status_code, 400)
        self.assertEqual(self.create(equipment_manifest=[{"name": "Torch", "quantity": True,
                                                         "condition": "good"}]).status_code, 400)
        self.assertEqual(self.create(equipment_manifest=[{"name": "Torch", "quantity": 1,
                                                         "condition": "invalid"}]).status_code, 400)
        self.assertEqual(self.create(equipment_manifest=[{"name": "Torch", "quantity": 1,
                                                         "condition": "good"}]*21).status_code, 400)
        self.assertEqual(ShiftHandover.objects.count(), 0)

    def test_expired_creation_window_rejected(self):
        self.out_shift.starts_at -= timedelta(days=8)
        self.out_shift.ends_at -= timedelta(days=8)
        self.out_shift.save()
        self.in_shift.starts_at -= timedelta(days=8)
        self.in_shift.ends_at -= timedelta(days=8)
        self.in_shift.save()
        self.assertEqual(self.create().status_code, 400)

    def test_hq_can_manage_only_its_company_and_queries_are_paginated(self):
        h = self.make()
        self.api.force_authenticate(user=self.hq)
        r = self.api.get(f"/api/v1/shift-handovers/?organisation={self.org.pk}&limit=1")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["total"], 1)
        self.assertEqual(r.data["summary"]["pending_receiver"], 1)
        self.assertFalse(r.data["results"][0]["can_review"])
        self.assertEqual(self.api.get("/api/v1/shift-handovers/?limit=101").status_code, 400)
        self.assertEqual(self.api.get("/api/v1/shift-handovers/?branch=bad").status_code, 400)
        self.api.force_authenticate(user=self.sibling_manager)
        self.assertEqual(self.api.get(f"/api/v1/shift-handovers/?organisation={self.org.pk}").data["total"], 0)

    def test_revoked_guard_grant_or_inactive_user_cannot_acknowledge(self):
        h = self.make()
        AccessGrant.objects.filter(user=self.incoming_user, role="guard").delete()
        self.api.force_authenticate(user=self.incoming_user)
        self.assertEqual(self.act(h.pk).status_code, 404)
        self.incoming_user.is_active = False
        self.incoming_user.save(update_fields=["is_active"])
        self.assertEqual(self.act(h.pk).status_code, 403)

    def test_rejected_by_supervisor_preserves_incident_and_duty_status(self):
        h = self.make()
        self.api.force_authenticate(user=self.incoming_user)
        self.assertEqual(self.act(h.pk).status_code, 200)
        self.api.force_authenticate(user=self.manager)
        response = self.act(h.pk, action="reject_supervisor", note="The radio count needs a physical recount.")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(ShiftHandover.objects.get(pk=h.pk).status, "rejected")
        self.assertEqual(Incident.objects.get(reference="UNRESOLVED-001").status, "investigating")
        self.assertEqual(self.create().status_code, 404)

    def test_anonymous_cannot_read_or_write(self):
        self.api.force_authenticate(user=None)
        self.assertEqual(self.api.get("/api/v1/shift-handovers/").status_code, 403)
        self.assertEqual(self.api.get("/api/v1/shift-handovers/candidates/").status_code, 403)
        self.assertEqual(self.create().status_code, 403)

    def test_postgresql_nullable_join_lock_is_avoided(self):
        from pathlib import Path
        view = Path(__file__).resolve().parents[1].joinpath("shift_handover_views.py").read_text()
        self.assertIn('.select_related("shift", "shift__site", "employee")', view)
        self.assertNotIn('.select_related("shift", "shift__branch", "shift__site", "employee")', view)

    def test_historical_private_briefing_hidden_after_outgoing_guard_grant_revocation(self):
        h = self.make()
        self.api.force_authenticate(user=self.outgoing_user)
        before = self.api.get("/api/v1/shift-handovers/")
        self.assertEqual(before.status_code, 200, before.data)
        self.assertEqual(before.data["total"], 1)
        self.assertEqual(len(before.data["results"][0]["incident_snapshot"]), 1)
        AccessGrant.objects.filter(user=self.outgoing_user, role="guard").delete()
        after = self.api.get("/api/v1/shift-handovers/")
        self.assertEqual(after.status_code, 200, after.data)
        self.assertEqual(after.data["total"], 0)
        self.assertEqual(after.data["results"], [])
        self.assertEqual(after.data["summary"]["overdue_all"], 0)
        self.api.force_authenticate(user=self.incoming_user)
        self.assertEqual(self.api.get("/api/v1/shift-handovers/").data["total"], 1)
        self.api.force_authenticate(user=self.manager)
        self.assertEqual(self.api.get("/api/v1/shift-handovers/").data["total"], 1)
        self.assertEqual(AuditEvent.objects.filter(resource_id=str(h.pk)).count(), 1)

    def test_transferred_or_inactive_incoming_employee_loses_private_history(self):
        h = self.make()
        self.api.force_authenticate(user=self.incoming_user)
        self.assertEqual(self.api.get("/api/v1/shift-handovers/").data["total"], 1)
        self.incoming_employee.branch = self.sibling_branch
        self.incoming_employee.save(update_fields=["branch"])
        self.assertEqual(self.api.get("/api/v1/shift-handovers/").data["total"], 0)
        self.incoming_employee.branch = self.branch
        self.incoming_employee.status = "suspended"
        self.incoming_employee.save(update_fields=["branch", "status"])
        self.assertEqual(self.api.get("/api/v1/shift-handovers/").data["total"], 0)
        self.api.force_authenticate(user=self.hq)
        self.assertEqual(self.api.get("/api/v1/shift-handovers/").data["total"], 1)
        self.assertEqual(h.status, "pending_receiver")

    def test_illustrative_receiver_followup_aging_and_filter_are_read_only(self):
        h = self.make()
        self.api.force_authenticate(user=self.manager)
        before = self.api.get("/api/v1/shift-handovers/")
        self.assertEqual(before.data["summary"]["overdue_receiver"], 0)
        self.assertFalse(before.data["results"][0]["followup_overdue"])
        audit_count = AuditEvent.objects.count()
        ShiftHandover.objects.filter(pk=h.pk).update(
            created_at=timezone.now()-timedelta(hours=2),
            receiver_followup_due_at=timezone.now()-timedelta(minutes=30))
        overdue = self.api.get("/api/v1/shift-handovers/?status=overdue_receiver")
        self.assertEqual(overdue.status_code, 200, overdue.data)
        self.assertEqual(overdue.data["total"], 1)
        self.assertEqual(overdue.data["summary"]["overdue_receiver"], 1)
        self.assertEqual(overdue.data["summary"]["overdue_all"], 1)
        self.assertEqual(overdue.data["summary"]["pending_receiver"], 1)
        self.assertTrue(overdue.data["results"][0]["followup_overdue"])
        self.assertIsNotNone(overdue.data["results"][0]["followup_due_at"])
        self.assertIn("Illustrative", overdue.data["results"][0]["followup_notice"])
        self.assertEqual(self.api.get(
            "/api/v1/shift-handovers/?status=overdue_supervisor").data["total"], 0)
        self.assertEqual(AuditEvent.objects.count(), audit_count)
        self.assertEqual(ShiftHandover.objects.get(pk=h.pk).status, "pending_receiver")

    def test_illustrative_supervisor_followup_after_actual_receipt(self):
        h = self.make()
        self.api.force_authenticate(user=self.incoming_user)
        self.assertEqual(self.act(h.pk).status_code, 200)
        self.api.force_authenticate(user=self.manager)
        before = self.api.get("/api/v1/shift-handovers/")
        self.assertEqual(before.data["summary"]["overdue_supervisor"], 0)
        ShiftHandover.objects.filter(pk=h.pk).update(
            received_at=timezone.now()-timedelta(hours=3),
            supervisor_followup_due_at=timezone.now()-timedelta(hours=1))
        audit_count = AuditEvent.objects.count()
        overdue = self.api.get("/api/v1/shift-handovers/?status=overdue_all")
        self.assertEqual(overdue.status_code, 200, overdue.data)
        self.assertEqual(overdue.data["total"], 1)
        self.assertEqual(overdue.data["summary"]["overdue_supervisor"], 1)
        self.assertEqual(overdue.data["summary"]["overdue_receiver"], 0)
        self.assertTrue(overdue.data["results"][0]["can_review"])
        self.assertTrue(overdue.data["results"][0]["followup_overdue"])
        self.assertEqual(ShiftHandover.objects.get(pk=h.pk).status, "pending_supervisor")
        self.assertEqual(AuditEvent.objects.count(), audit_count)
        self.api.force_authenticate(user=self.sibling_manager)
        self.assertEqual(self.api.get(
            "/api/v1/shift-handovers/?status=overdue_all").data["total"], 0)

    def test_followup_query_validation_and_unknown_status(self):
        self.make()
        self.assertEqual(self.api.get(
            "/api/v1/shift-handovers/?status=overdue_unknown").status_code, 400)
        self.assertEqual(self.api.get(
            "/api/v1/shift-handovers/?status=overdue_all&offset=-1").status_code, 400)

    def test_audited_timeline_is_scoped_allowlisted_and_read_only(self):
        h = self.make()
        prior = AuditEvent.objects.count()
        response = self.api.get(f"/api/v1/shift-handovers/{h.pk}/events/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(len(response.data["results"]), 1)
        item = response.data["results"][0]
        self.assertEqual(item["event_type"], "shift_handover_initiated")
        self.assertEqual(item["actor"], self.outgoing_user.username)
        self.assertEqual(set(item), {"event_id", "occurred_at", "label", "actor", "event_type"})
        self.assertNotIn("outgoing_summary", str(response.data))
        self.assertNotIn("equipment_manifest", str(response.data))
        self.assertNotIn("UNRESOLVED-001", str(response.data))
        self.assertEqual(AuditEvent.objects.count(), prior)
        self.api.force_authenticate(user=self.incoming_user)
        self.assertEqual(self.act(h.pk).status_code, 200)
        self.api.force_authenticate(user=self.manager)
        self.assertEqual(self.act(h.pk, action="approve",
                                  note="Independently reviewed the gate log and written handover.").status_code, 200)
        count_before = AuditEvent.objects.count()
        after = self.api.get(f"/api/v1/shift-handovers/{h.pk}/events/")
        self.assertEqual(after.status_code, 200, after.data)
        self.assertEqual([x["event_type"] for x in after.data["results"]], [
            "shift_handover_initiated", "shift_handover_acknowledge", "shift_handover_approve",
        ])
        self.assertEqual(AuditEvent.objects.count(), count_before)
        self.assertEqual(self.api.post(f"/api/v1/shift-handovers/{h.pk}/events/",{},format="json").status_code,405)

    def test_timeline_hidden_for_sibling_site_scope_revoked_guard_and_inactive_user(self):
        h = self.make()
        for user in (self.sibling_manager, self.fake_manager, self.bad_guard):
            self.api.force_authenticate(user=user)
            self.assertEqual(
                self.api.get(f"/api/v1/shift-handovers/{h.pk}/events/").status_code,404)
        self.api.force_authenticate(user=self.outgoing_user)
        self.assertEqual(self.api.get(f"/api/v1/shift-handovers/{h.pk}/events/").status_code,200)
        AccessGrant.objects.filter(user=self.outgoing_user, role="guard").delete()
        self.assertEqual(self.api.get(f"/api/v1/shift-handovers/{h.pk}/events/").status_code,404)
        self.api.force_authenticate(user=self.manager)
        self.assertEqual(self.api.get(f"/api/v1/shift-handovers/{h.pk}/events/").status_code,200)
        self.manager.is_active = False
        self.manager.save(update_fields=["is_active"])
        self.assertEqual(self.api.get(f"/api/v1/shift-handovers/{h.pk}/events/").status_code,404)
        self.api.force_authenticate(user=None)
        self.assertEqual(self.api.get(f"/api/v1/shift-handovers/{h.pk}/events/").status_code,403)

    def test_manager_csv_register_excludes_private_briefings_and_sanitizes_spreadsheets(self):
        import csv
        import io
        h = self.make()
        self.site.name = "=HYPERLINK(unsafe)"
        self.site.save(update_fields=["name"])
        self.api.force_authenticate(user=self.manager)
        response = self.api.get("/api/v1/shift-handovers/export/?days=30")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        records = list(csv.reader(io.StringIO(response.content.decode("utf-8"))))
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0][0], "Handover ID")
        self.assertEqual(records[1][0], str(h.pk))
        self.assertEqual(records[1][3], "'=HYPERLINK(unsafe)")
        self.assertNotIn("UNRESOLVED-001", str(records))
        self.assertNotIn("north fence alarm", str(records))
        self.assertNotIn("Site radio", str(records))
        self.assertNotIn("Charged", str(records))
        self.assertEqual(AuditEvent.objects.filter(resource_id=str(h.pk)).count(),1)

    def test_manager_csv_register_neutralizes_disguised_formula_prefixes(self):
        import csv
        import io
        self.make()
        self.api.force_authenticate(user=self.manager)
        for name in ("  =1+1", "\uFEFF=1+1", "\u200B@SUM(1,1)", "＝1+1", "\t+1+1"):
            with self.subTest(name=name):
                self.site.name=name
                self.site.save(update_fields=["name"])
                response=self.api.get("/api/v1/shift-handovers/export/?days=30")
                self.assertEqual(response.status_code,200)
                records=list(csv.reader(io.StringIO(response.content.decode("utf-8"))))
                self.assertEqual(records[1][3],"'" + name.replace("\t"," "))
        self.site.name='Synthetic, "Quoted site"'
        self.site.save(update_fields=["name"])
        response=self.api.get("/api/v1/shift-handovers/export/?days=30")
        records=list(csv.reader(io.StringIO(response.content.decode("utf-8"))))
        self.assertEqual(records[1][3],self.site.name)

    def test_manager_csv_register_rejects_nonmanager_and_cross_branch_leak(self):
        import csv
        import io
        self.make()
        for user in (self.outgoing_user, self.incoming_user, self.fake_manager,
                     self.bad_guard):
            self.api.force_authenticate(user=user)
            self.assertEqual(self.api.get("/api/v1/shift-handovers/export/").status_code,403)
        self.api.force_authenticate(user=self.sibling_manager)
        response = self.api.get("/api/v1/shift-handovers/export/")
        self.assertEqual(response.status_code,200,response.data if hasattr(response,"data") else "")
        self.assertEqual(len(list(csv.reader(io.StringIO(response.content.decode())))),1)
        self.api.force_authenticate(user=self.hq)
        self.assertEqual(len(list(csv.reader(io.StringIO(
            self.api.get("/api/v1/shift-handovers/export/").content.decode())))),2)

    def test_manager_csv_aging_filters_and_input_validation(self):
        import csv
        import io
        h=self.make()
        self.api.force_authenticate(user=self.manager)
        for query in ("days=0","days=31","status=unavailable","branch=0",
                      "organisation=-1","days=abc","branch=%EF%BC%91"):
            self.assertEqual(self.api.get(
                "/api/v1/shift-handovers/export/?"+query).status_code,400,query)
        response=self.api.get("/api/v1/shift-handovers/export/?status=overdue_all")
        self.assertEqual(len(list(csv.reader(io.StringIO(response.content.decode())))),1)
        ShiftHandover.objects.filter(pk=h.pk).update(
            created_at=timezone.now()-timedelta(hours=2),
            receiver_followup_due_at=timezone.now()-timedelta(minutes=30))
        response=self.api.get("/api/v1/shift-handovers/export/?status=overdue_all")
        self.assertEqual(response.status_code,200)
        self.assertEqual(len(list(csv.reader(io.StringIO(response.content.decode())))),2)
        self.assertEqual(self.api.post(
            "/api/v1/shift-handovers/export/",{},format="json").status_code,405)

    def test_rejected_handover_can_be_resubmitted_with_recorded_lineage(self):
        first = self.make()
        self.api.force_authenticate(user=self.incoming_user)
        self.assertEqual(self.act(
            first.pk, action="reject_receiver",
            note="The key cabinet inventory did not match the declaration.").status_code,200)
        self.api.force_authenticate(user=self.outgoing_user)
        candidates=self.api.get("/api/v1/shift-handovers/candidates/")
        self.assertEqual(candidates.status_code,200)
        self.assertIn(self.outgoing.pk, [r["id"] for r in candidates.data["results"]])
        retry=self.create(outgoing_summary="Corrected radio and key declarations after incoming dispute.")
        self.assertEqual(retry.status_code,201,retry.data)
        latest=ShiftHandover.objects.get(pk=retry.data["handover"]["id"])
        self.assertNotEqual(latest.pk,first.pk)
        self.assertEqual(latest.status,"pending_receiver")
        self.assertEqual(retry.data["handover"]["prior_rejected_handover_id"],first.pk)
        first.refresh_from_db()
        self.assertEqual(first.status,"rejected")
        recorded=AuditEvent.objects.filter(
            action="shift_handover_initiated",resource_id=str(latest.pk)).get()
        self.assertEqual(recorded.changes["retry_of_rejected_handover_id"],first.pk)
        self.assertEqual(self.create().status_code,409)

    def test_approved_handover_must_not_be_repeated_for_same_duty(self):
        handover=self.make()
        self.api.force_authenticate(user=self.incoming_user)
        self.assertEqual(self.act(handover.pk).status_code,200)
        self.api.force_authenticate(user=self.manager)
        self.assertEqual(self.act(
            handover.pk,action="approve",
            note="Independently compared the handover notes and shift ledger.").status_code,200)
        self.api.force_authenticate(user=self.outgoing_user)
        new_candidate_ids=[x["id"] for x in self.api.get(
            "/api/v1/shift-handovers/candidates/").data["results"]]
        self.assertNotIn(self.outgoing.pk,new_candidate_ids)
        response=self.create()
        self.assertEqual(response.status_code,409,response.data)
        self.assertEqual(ShiftHandover.objects.count(),1)
        self.assertEqual(ShiftHandover.objects.get().status,"approved")

    def policy(self, user, org=None, branch=None, receiver=45, supervisor=75, **extra):
        self.api.force_authenticate(user=user)
        return self.api.post("/api/v1/shift-handovers/followup-policy/", {
            "organisation": org or self.org.pk, "branch": branch,
            "receiver_minutes": receiver, "supervisor_minutes": supervisor,
            "reason": "Documented operational follow-up timing for next guard duties.",
            **extra,
        }, format="json")

    def test_company_default_and_branch_override_followup_snapshots_do_not_rewrite_existing_duties(self):
        old = self.make()
        self.assertEqual(old.receiver_followup_minutes, 30)
        self.assertEqual(old.supervisor_followup_minutes, 120)
        self.assertEqual(old.followup_policy_source, "built_in")
        original_due = old.receiver_followup_due_at
        response = self.policy(self.hq, receiver=45, supervisor=80)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["source"], "company")
        company = self.api.get(
            f"/api/v1/shift-handovers/followup-policy/?organisation={self.org.pk}"
        )
        self.assertEqual(company.status_code, 200, company.data)
        self.assertEqual(company.data["receiver_minutes"], 45)
        self.assertEqual(company.data["source"], "company")
        inherited = self.api.get(
            f"/api/v1/shift-handovers/followup-policy/?organisation={self.org.pk}&branch={self.branch.pk}"
        )
        self.assertEqual(inherited.status_code, 200, inherited.data)
        self.assertEqual(inherited.data["source"], "company")
        self.assertFalse(inherited.data["custom"])
        response = self.policy(self.manager, branch=self.branch.pk,
                               receiver=12, supervisor=25)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["source"], "branch")
        self.api.force_authenticate(user=self.incoming_user)
        self.assertEqual(self.act(old.pk, action="reject_receiver",
                    note="Correcting the written control-room and site equipment briefing."
                    ).status_code, 200)
        self.api.force_authenticate(user=self.outgoing_user)
        retry = self.create()
        self.assertEqual(retry.status_code, 201, retry.data)
        new = ShiftHandover.objects.get(pk=retry.data["handover"]["id"])
        self.assertEqual(new.followup_policy_source, "branch")
        self.assertEqual(new.receiver_followup_minutes, 12)
        self.assertEqual(new.supervisor_followup_minutes, 25)
        self.assertAlmostEqual(
            (new.receiver_followup_due_at -
                max(new.created_at, self.in_shift.starts_at)).total_seconds(),
            12 * 60, delta=1)
        old.refresh_from_db()
        self.assertEqual(old.receiver_followup_due_at, original_due)
        self.assertEqual(old.supervisor_followup_minutes, 120)
        self.api.force_authenticate(user=self.incoming_user)
        self.assertEqual(self.act(new.pk, action="acknowledge",
            note="I have read the corrected safety briefing and equipment declaration."
            ).status_code, 200)
        new.refresh_from_db()
        self.assertEqual(new.status, "pending_supervisor")
        self.assertAlmostEqual((new.supervisor_followup_due_at -
                                new.received_at).total_seconds(), 25*60, delta=1)
        saved_due = new.supervisor_followup_due_at
        self.assertEqual(self.policy(self.manager, branch=self.branch.pk,
                    receiver=50, supervisor=200).status_code, 200)
        new.refresh_from_db()
        self.assertEqual(new.supervisor_followup_due_at, saved_due)
        self.assertEqual(new.supervisor_followup_minutes, 25)
        self.assertEqual(ShiftHandoverFollowupPolicy.objects.count(), 2)

    def test_policy_authorization_branch_company_and_other_company_isolation(self):
        path=f"/api/v1/shift-handovers/followup-policy/?organisation={self.org.pk}"
        self.api.force_authenticate(user=self.manager)
        self.assertEqual(self.api.get(path).status_code, 403)
        self.assertEqual(self.policy(self.manager).status_code, 403)
        self.assertEqual(self.policy(self.manager, branch=self.sibling_branch.pk).status_code, 403)
        self.assertEqual(self.policy(self.manager, org=self.other_org.pk,
                    branch=self.branch.pk).status_code, 404)
        self.api.force_authenticate(user=self.fake_manager)
        self.assertEqual(self.api.get(path).status_code, 403)
        self.assertEqual(self.policy(self.fake_manager,
                    branch=self.branch.pk).status_code, 403)
        self.api.force_authenticate(user=self.outgoing_user)
        self.assertEqual(self.api.get(path).status_code, 403)
        self.assertEqual(self.policy(self.outgoing_user,
                    branch=self.branch.pk).status_code, 403)
        self.api.force_authenticate(user=self.sibling_manager)
        self.assertEqual(self.api.get(
                    f"{path}&branch={self.branch.pk}").status_code, 403)
        self.assertEqual(self.policy(self.sibling_manager,
                    branch=self.sibling_branch.pk).status_code, 200)
        self.assertEqual(self.policy(self.hq, receiver=41, supervisor=61).status_code, 200)
        self.assertEqual(ShiftHandoverFollowupPolicy.objects.count(), 2)
        self.hq.is_active = False
        self.hq.save(update_fields=["is_active"])
        self.assertEqual(self.policy(self.hq).status_code, 403)

    def test_policy_validates_limits_and_reason_and_never_creates_unapproved_entries(self):
        for fields in (
            {"receiver": 0}, {"supervisor": 2881},
            {"receiver": True}, {"receiver": "30"},
            {"receiver": -10}, {"reason": "short"},
            {"org": self.other_org.pk}, {"branch": -4},
        ):
            response = self.policy(self.hq, **{**{'branch': self.branch.pk}, **fields})
            self.assertIn(response.status_code, (400,403,404), response.data)
        self.assertEqual(ShiftHandoverFollowupPolicy.objects.count(), 0)
        self.assertEqual(AuditEvent.objects.filter(
            action="shift_handover_followup_policy_saved").count(), 0)
        response = self.policy(self.hq, branch=self.branch.pk, receiver=2880,
                               supervisor=2880)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(AuditEvent.objects.filter(
            action="shift_handover_followup_policy_saved").count(), 1)
        response = self.api.get(f"/api/v1/shift-handovers/followup-policy/"
                                f"?organisation={self.org.pk}&branch={self.branch.pk}")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response["Cache-Control"], "private, no-store")

    def test_missing_policy_uses_stable_legacy_deadline_not_new_company_default(self):
        h = self.make()
        ShiftHandover.objects.filter(pk=h.pk).update(
            receiver_followup_minutes=None, supervisor_followup_minutes=None,
            receiver_followup_due_at=None, supervisor_followup_due_at=None,
            followup_policy_source="legacy_default",
            created_at=timezone.now()-timedelta(minutes=95),
        )
        self.assertEqual(self.policy(self.hq, receiver=280, supervisor=450).status_code, 200)
        self.api.force_authenticate(user=self.manager)
        before = AuditEvent.objects.count()
        response = self.api.get("/api/v1/shift-handovers/?status=overdue_receiver")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["total"], 1)
        self.assertTrue(response.data["results"][0]["followup_overdue"])
        self.assertEqual(response.data["results"][0]["receiver_followup_minutes"], 30)
        self.assertEqual(response.data["results"][0]["followup_policy_source"], "legacy_default")
        self.assertEqual(AuditEvent.objects.count(), before)

    def test_due_counts_follow_snapshots_not_current_global_defaults(self):
        self.assertEqual(self.policy(self.hq, receiver=1, supervisor=1).status_code, 200)
        self.api.force_authenticate(user=self.outgoing_user)
        handover = self.make()
        self.assertEqual(handover.receiver_followup_minutes, 1)
        ShiftHandover.objects.filter(pk=handover.pk).update(
            receiver_followup_due_at=timezone.now()-timedelta(seconds=3)
        )
        self.api.force_authenticate(user=self.hq)
        count = self.api.get("/api/v1/shift-handovers/?status=overdue_all")
        self.assertEqual(count.status_code, 200, count.data)
        self.assertEqual(count.data["total"], 1)
        self.assertTrue(count.data["results"][0]["followup_overdue"])
        self.assertEqual(self.policy(self.hq, receiver=200,
                    supervisor=250).status_code, 200)
        unchanged = self.api.get("/api/v1/shift-handovers/?status=overdue_all")
        self.assertEqual(unchanged.data["total"], 1)
        self.api.force_authenticate(user=self.sibling_manager)
        self.assertEqual(self.api.get(
            "/api/v1/shift-handovers/?status=overdue_all").data["total"], 0)

    def test_previous_release_can_insert_after_additive_schema_upgrade(self):
        # Use the actual 0032 historical ORM state against the current schema.
        # The old runtime does not include the five new fields in its INSERT.
        from django.db import connection
        from django.db.migrations.loader import MigrationLoader
        historical = MigrationLoader(connection).project_state(
            ("operations", "0032_shifthandover")
        ).apps.get_model("operations", "ShiftHandover")
        row = historical.objects.create(
            organisation_id=self.org.pk, branch_id=self.branch.pk,
            site_id=self.site.pk, outgoing_id=self.outgoing.pk,
            incoming_id=self.incoming.pk, initiated_by_id=self.outgoing_user.pk,
            outgoing_summary="Legacy runtime compatibility fixture.",
        )
        current = ShiftHandover.objects.get(pk=row.pk)
        self.assertEqual(current.followup_policy_source, "legacy_default")
        self.assertIsNone(current.receiver_followup_due_at)
        self.assertIsNone(current.supervisor_followup_due_at)
        historical.objects.filter(pk=row.pk).update(receiver_note="Legacy update")
        current.refresh_from_db()
        self.assertEqual(current.receiver_note, "Legacy update")
        self.assertEqual(current.followup_policy_source, "legacy_default")

    def test_reminder_scan_is_idempotent_and_rechecks_recipient_scope(self):
        from operations.handover_reminder_service import scan_handover_reminders
        from operations.models import HandoverReminder
        h = self.make()
        now = timezone.now()
        self.assertEqual(scan_handover_reminders(now), 0)
        ShiftHandover.objects.filter(pk=h.pk).update(
            receiver_followup_due_at=now-timedelta(minutes=1))
        self.assertEqual(scan_handover_reminders(now), 1)
        self.assertEqual(scan_handover_reminders(now), 0)
        item = HandoverReminder.objects.get(handover=h)
        self.assertEqual(item.recipient_id, self.incoming_user.pk)
        path = "/api/v1/shift-handovers/my-reminders/"
        self.api.force_authenticate(user=self.outgoing_user)
        self.assertEqual(self.api.get(path).data["unread"], 0)
        self.assertEqual(self.api.post(f"{path}{item.pk}/read/", {}, format="json").status_code, 404)
        self.api.force_authenticate(user=self.incoming_user)
        self.assertEqual(self.api.get(path).data["unread"], 1)
        self.assertEqual(self.api.get(path)["Cache-Control"], "private, no-store")
        first = self.api.post(f"{path}{item.pk}/read/", {}, format="json")
        second = self.api.post(f"{path}{item.pk}/read/", {}, format="json")
        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(first.data, second.data)
        self.assertEqual(self.api.get(path).data["unread"], 0)
        self.assertEqual(ShiftHandover.objects.get(pk=h.pk).status, "pending_receiver")
        AccessGrant.objects.filter(user=self.incoming_user, role="guard").delete()
        self.assertEqual(self.api.get(path).data["results"], [])
        self.assertEqual(self.api.post(f"{path}{item.pk}/read/", {}, format="json").status_code, 404)

    def test_supervisor_reminder_only_for_current_independent_managers(self):
        from operations.handover_reminder_service import scan_handover_reminders
        from operations.models import HandoverReminder
        h = self.make()
        self.api.force_authenticate(user=self.incoming_user)
        self.assertEqual(self.act(h.pk).status_code, 200)
        now = timezone.now()
        ShiftHandover.objects.filter(pk=h.pk).update(
            supervisor_followup_due_at=now-timedelta(minutes=1))
        AccessGrant.objects.create(user=self.incoming_user, organisation=self.org,
                                   branch=self.branch, role="supervisor")
        self.assertEqual(scan_handover_reminders(now), 2)
        self.assertEqual(scan_handover_reminders(now), 0)
        self.assertEqual(set(HandoverReminder.objects.values_list("recipient_id", flat=True)),
                         {self.manager.pk, self.hq.pk})
        path = "/api/v1/shift-handovers/my-reminders/"
        for user in (self.sibling_manager, self.fake_manager, self.incoming_user):
            self.api.force_authenticate(user=user)
            self.assertEqual(self.api.get(path).data["results"], [])
        self.api.force_authenticate(user=self.manager)
        self.assertEqual(self.api.get(path).data["unread"], 1)
        self.assertEqual(self.act(h.pk, action="approve").status_code, 200)
        self.assertEqual(self.api.get(path).data["results"], [])
        self.assertEqual(scan_handover_reminders(now), 0)

    def test_handover_escalation_independent_approval_links_existing_incident(self):
        from operations.models import HandoverEscalation, ControlRoomCase, ControlRoomEvent
        h = self.make()
        incident = Incident.objects.get(reference="UNRESOLVED-001")
        path = f"/api/v1/shift-handovers/{h.pk}/escalations/"
        self.api.force_authenticate(user=self.outgoing_user)
        self.assertEqual(self.api.get(path).data["candidates"][0]["id"], incident.pk)
        data = {"incident": incident.pk, "reason": "Unresolved site incident needs control-room coordination."}
        r = self.api.post(path, data, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(self.api.post(path, data, format="json").status_code, 409)
        self.assertEqual(ControlRoomCase.objects.count(), 0)
        self.assertNotIn("reason", r.data)
        item = HandoverEscalation.objects.get()
        review = f"/api/v1/control-room/handover-escalations/{item.pk}/review/"
        decision = {"action": "approve", "note": "Independent review confirms internal coordination is necessary."}
        self.api.force_authenticate(user=self.sibling_manager)
        self.assertEqual(self.api.post(review, decision, format="json").status_code, 404)
        self.api.force_authenticate(user=self.manager)
        r = self.api.post(review, decision, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["state"], "approved")
        case = ControlRoomCase.objects.get(incident=incident)
        self.assertEqual(case.state, "queued")
        self.assertIsNone(case.assigned_to_id)
        self.assertEqual(ControlRoomEvent.objects.filter(case=case, action="opened").count(), 1)
        self.assertEqual(self.api.post(review, decision, format="json").status_code, 409)
        self.assertEqual(ShiftHandover.objects.get(pk=h.pk).status, "pending_receiver")

    def test_handover_escalation_rejects_self_review_and_stale_incident(self):
        from operations.models import HandoverEscalation, ControlRoomCase
        h = self.make()
        incident = Incident.objects.get(reference="UNRESOLVED-001")
        path = f"/api/v1/shift-handovers/{h.pk}/escalations/"
        self.api.force_authenticate(user=self.manager)
        data = {"incident": incident.pk, "reason": "Request independent review of the unresolved incident."}
        self.assertEqual(self.api.post(path, data, format="json").status_code, 201)
        item = HandoverEscalation.objects.get()
        review = f"/api/v1/control-room/handover-escalations/{item.pk}/review/"
        decision = {"action": "approve", "note": "Independent review of the unresolved incident."}
        self.assertEqual(self.api.post(review, decision, format="json").status_code, 403)
        incident.status = "resolved"
        incident.save(update_fields=["status"])
        self.api.force_authenticate(user=self.hq)
        self.assertEqual(self.api.post(review, decision, format="json").status_code, 409)
        decision["action"] = "reject"
        self.assertEqual(self.api.post(review, decision, format="json").status_code, 200)
        self.assertEqual(ControlRoomCase.objects.count(), 0)
        self.api.force_authenticate(user=self.sibling_manager)
        self.assertEqual(self.api.get(path).status_code, 404)
        self.assertEqual(self.api.get("/api/v1/control-room/handover-escalations/").data["total"], 0)

    def test_handover_escalation_reuses_active_case_and_hides_revoked_guard(self):
        from operations.models import HandoverEscalation, ControlRoomCase, ControlRoomEvent
        h = self.make()
        incident = Incident.objects.get(reference="UNRESOLVED-001")
        path = f"/api/v1/shift-handovers/{h.pk}/escalations/"
        self.api.force_authenticate(user=self.outgoing_user)
        r = self.api.post(path, {"incident": incident.pk,
            "reason": "Existing unresolved incident needs continued coordination."}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        item = HandoverEscalation.objects.get()
        AccessGrant.objects.filter(user=self.outgoing_user, role="guard").delete()
        self.assertEqual(self.api.get(path).status_code, 404)
        case = ControlRoomCase.objects.create(incident=incident, opened_by=self.hq)
        self.api.force_authenticate(user=self.manager)
        r = self.api.post(f"/api/v1/control-room/handover-escalations/{item.pk}/review/",
            {"action": "approve", "note": "Link this request to existing internal case."}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["case"], case.pk)
        self.assertEqual(ControlRoomCase.objects.filter(incident=incident).count(), 1)
        self.assertEqual(ControlRoomEvent.objects.filter(case=case, action="note").count(), 1)
        case.refresh_from_db()
        self.assertEqual(case.state, "queued")
        self.assertIsNone(case.assigned_to_id)

    def test_client_submission_replay_preserves_original_even_after_rejection(self):
        import uuid
        key = str(uuid.uuid4())
        first = self.create(client_submission_id=key)
        self.assertEqual(first.status_code, 201, first.data)
        pk = first.data["handover"]["id"]
        self.api.force_authenticate(user=self.incoming_user)
        self.assertEqual(self.act(pk, action="reject_receiver").status_code, 200)
        self.api.force_authenticate(user=self.outgoing_user)
        replay = self.create(client_submission_id=key)
        self.assertEqual(replay.status_code, 200, replay.data)
        self.assertTrue(replay.data["replayed"])
        self.assertEqual(replay.data["handover"]["id"], pk)
        self.assertEqual(replay.data["handover"]["status"], "rejected")
        self.assertEqual(ShiftHandover.objects.count(), 1)
        self.assertEqual(AuditEvent.objects.filter(action="shift_handover_initiated").count(), 1)
        self.assertEqual(self.create(client_submission_id=key,
            outgoing_summary="Different briefing submitted with the original identifier.").status_code, 409)
        AccessGrant.objects.filter(user=self.outgoing_user, role="guard").delete()
        self.assertEqual(self.create(client_submission_id=key).status_code, 404)

    def test_client_submission_key_validation_and_new_corrected_attempt(self):
        import uuid
        self.assertEqual(self.create(client_submission_id="not-a-uuid").status_code, 400)
        key = str(uuid.uuid4())
        first = self.create(client_submission_id=key)
        self.assertEqual(first.status_code, 201, first.data)
        self.api.force_authenticate(user=self.incoming_user)
        self.assertEqual(self.act(first.data["handover"]["id"], action="reject_receiver").status_code, 200)
        self.api.force_authenticate(user=self.outgoing_user)
        self.assertEqual(self.create(client_submission_id=str(uuid.uuid4())).status_code, 201)
        self.assertEqual(ShiftHandover.objects.count(), 2)

    def test_draft_candidate_account_and_branch_scope(self):
        r = self.api.get("/api/v1/shift-handovers/candidates/", {"branch": self.branch.pk})
        self.assertEqual(r.data["draft_account"], str(self.outgoing_user.pk))
        self.assertEqual(r["Cache-Control"], "private, no-store")
        self.assertTrue(r.data["results"])
        r = self.api.get("/api/v1/shift-handovers/candidates/", {"branch": self.sibling_branch.pk})
        self.assertEqual(r.data["results"], [])

    def test_tagged_equipment_transfer_requires_three_parties_and_approved_handover(self):
        from operations.models import SiteEquipment, EquipmentReconciliation
        h = self.make()
        self.api.force_authenticate(user=self.manager)
        register = "/api/v1/equipment/register/"
        data = {"site": self.site.pk, "custodian": self.outgoing_employee.pk,
                "tag": "RADIO-001", "name": "Site radio", "condition": "good",
                "note": "Register baseline custody from physical register."}
        first = self.api.post(register, data, format="json")
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(self.api.post(register, data, format="json").status_code, 409)
        self.api.force_authenticate(user=self.sibling_manager)
        self.assertEqual(self.api.get(register).data["total"], 0)
        self.api.force_authenticate(user=self.outgoing_user)
        path = f"/api/v1/shift-handovers/{h.pk}/equipment/"
        self.assertEqual(self.api.get(path).data["candidates"][0]["id"], first.data["id"])
        request = {"equipment": first.data["id"], "condition": "good", "note": "Radio supplied for replacement officer."}
        transfer = self.api.post(path, request, format="json")
        self.assertEqual(transfer.status_code, 201, transfer.data)
        self.assertEqual(self.api.post(path, request, format="json").status_code, 409)
        action = f"/api/v1/equipment/reconciliations/{transfer.data['id']}/action/"
        self.assertEqual(self.api.post(action, {"action": "approve", "note": "Attempt own approval."}, format="json").status_code, 403)
        self.api.force_authenticate(user=self.incoming_user)
        self.assertEqual(self.api.post(action, {"action": "receive", "condition": "good", "note": "Radio checked and reported in good condition."}, format="json").status_code, 200)
        self.assertEqual(self.act(h.pk).status_code, 200)
        self.api.force_authenticate(user=self.manager)
        decision = {"action": "approve", "note": "Independent review of both officers reports."}
        self.assertEqual(self.api.post(action, decision, format="json").status_code, 409)
        self.assertEqual(self.act(h.pk, action="approve").status_code, 200)
        result = self.api.post(action, decision, format="json")
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["state"], "transferred")
        item = SiteEquipment.objects.get()
        self.assertEqual(item.custodian_id, self.incoming_employee.pk)
        self.assertEqual(item.revision, 2)
        self.assertEqual(self.api.post(action, decision, format="json").status_code, 409)
        self.assertEqual(EquipmentReconciliation.objects.count(), 1)

    def test_missing_equipment_report_quarantines_without_moving_custody(self):
        from operations.models import SiteEquipment
        h = self.make()
        item = SiteEquipment.objects.create(organisation=self.org, branch=self.branch,
            site=self.site, custodian=self.outgoing_employee, registered_by=self.manager,
            tag="KEY-001", name="Site key")
        path = f"/api/v1/shift-handovers/{h.pk}/equipment/"
        r = self.api.post(path, {"equipment": item.pk, "condition": "good",
            "note": "Outgoing reports the key present."}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        action = f"/api/v1/equipment/reconciliations/{r.data['id']}/action/"
        self.api.force_authenticate(user=self.incoming_user)
        self.assertEqual(self.api.post(action, {"action": "receive", "condition": "missing",
            "note": "Incoming officer could not find key."}, format="json").status_code, 200)
        self.assertEqual(self.act(h.pk).status_code, 200)
        self.api.force_authenticate(user=self.manager)
        self.assertEqual(self.act(h.pk, action="approve").status_code, 200)
        r = self.api.post(action, {"action": "approve", "note": "Record unresolved missing item exception."}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["state"], "exception")
        item.refresh_from_db()
        self.assertEqual(item.condition, "missing")
        self.assertTrue(item.quarantined)
        self.assertEqual(item.custodian_id, self.outgoing_employee.pk)

    def test_equipment_mismatch_does_not_invent_damage_and_sibling_cannot_review(self):
        from operations.models import SiteEquipment
        h = self.make()
        item = SiteEquipment.objects.create(organisation=self.org, branch=self.branch,
            site=self.site, custodian=self.outgoing_employee, registered_by=self.manager,
            tag="TORCH-001", name="Torch", condition="good")
        path = f"/api/v1/shift-handovers/{h.pk}/equipment/"
        r = self.api.post(path, {"equipment": item.pk, "condition": "good",
            "note": "Outgoing reports usable torch."}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        action = f"/api/v1/equipment/reconciliations/{r.data['id']}/action/"
        self.api.force_authenticate(user=self.sibling_manager)
        self.assertEqual(self.api.get(path).status_code, 404)
        self.assertEqual(self.api.post(action, {"action": "approve",
            "note": "Unauthorized sibling branch review."}, format="json").status_code, 404)
        self.api.force_authenticate(user=self.incoming_user)
        self.assertEqual(self.api.post(action, {"action": "receive", "condition": "worn",
            "note": "Incoming reports wear on the torch."}, format="json").status_code, 200)
        self.assertEqual(self.act(h.pk, action="reject_receiver").status_code, 200)
        self.api.force_authenticate(user=self.manager)
        r = self.api.post(action, {"action": "approve",
            "note": "Record conflicting condition as an exception."}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["state"], "exception")
        item.refresh_from_db()
        self.assertTrue(item.quarantined)
        self.assertEqual(item.condition, "good")
        self.assertEqual(item.custodian_id, self.outgoing_employee.pk)

    def test_equipment_recovery_requires_distinct_manager_and_preserves_holder(self):
        from operations.models import SiteEquipment
        item = SiteEquipment.objects.create(organisation=self.org, branch=self.branch,
            site=self.site, custodian=self.outgoing_employee, registered_by=self.manager,
            tag="RADIO-REPAIR", name="Radio", condition="faulty", quarantined=True)
        path = f"/api/v1/equipment/{item.pk}/recoveries/"
        self.api.force_authenticate(user=self.manager)
        body = {"kind": "repaired", "condition": "good", "note": "Reported repair and manual function check."}
        r = self.api.post(path, body, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(self.api.post(path, body, format="json").status_code, 409)
        action = f"/api/v1/equipment/recoveries/{r.data['id']}/review/"
        decision = {"action": "approve", "note": "Independent inspection report reviewed."}
        self.assertEqual(self.api.post(action, decision, format="json").status_code, 403)
        self.api.force_authenticate(user=self.sibling_manager)
        self.assertEqual(self.api.post(action, decision, format="json").status_code, 404)
        self.assertEqual(self.api.get(f"/api/v1/equipment/{item.pk}/history/").status_code, 404)
        self.api.force_authenticate(user=self.hq)
        self.assertEqual(self.api.post(action, decision, format="json").status_code, 200)
        item.refresh_from_db()
        self.assertEqual(item.custodian_id, self.outgoing_employee.pk)
        self.assertEqual(item.condition, "good")
        self.assertFalse(item.quarantined)
        self.assertEqual(item.revision, 2)
        self.assertEqual(self.api.post(action, decision, format="json").status_code, 409)
        self.assertEqual(self.api.get(f"/api/v1/equipment/{item.pk}/history/").data["recovery_total"], 1)

    def test_replacement_preserves_old_tag_and_creates_linked_inventory(self):
        from operations.models import SiteEquipment
        item = SiteEquipment.objects.create(organisation=self.org, branch=self.branch,
            site=self.site, custodian=self.outgoing_employee, registered_by=self.manager,
            tag="KEY-OLD", name="Old key", condition="missing", quarantined=True)
        path = f"/api/v1/equipment/{item.pk}/recoveries/"
        self.api.force_authenticate(user=self.manager)
        r = self.api.post(path, {"kind": "replaced", "condition": "good",
            "replacement_tag": "KEY-NEW", "replacement_name": "New key",
            "note": "Reported replacement for missing tagged key."}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.api.force_authenticate(user=self.hq)
        r = self.api.post(f"/api/v1/equipment/recoveries/{r.data['id']}/review/",
            {"action": "approve", "note": "Independent replacement report reviewed."}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        item.refresh_from_db()
        self.assertTrue(item.retired)
        self.assertTrue(item.quarantined)
        self.assertEqual(item.condition, "missing")
        new = SiteEquipment.objects.get(pk=r.data["replacement_id"])
        self.assertEqual(new.tag, "KEY-NEW")
        self.assertEqual(new.custodian_id, item.custodian_id)
        self.assertFalse(new.retired)
        self.assertFalse(new.quarantined)
        response = self.api.get("/api/v1/equipment/register/", {"q": "key", "state": "retired"})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual([x["id"] for x in response.data["results"]], [item.pk])

    def test_bounded_reminder_scan_resumes_and_is_idempotent(self):
        from operations.handover_reminder_service import scan_handover_reminder_batch
        from operations.models import HandoverReminder,ScanCheckpoint
        original=self.make()
        now=timezone.now()
        ShiftHandover.objects.filter(pk=original.pk).update(receiver_followup_due_at=now-timedelta(minutes=1))
        # A separate pair, same approved scope, with an independent overdue handover.
        other_shift=Shift.objects.create(organisation=self.org,branch=self.branch,site=self.site,
            starts_at=self.out_shift.starts_at-timedelta(days=1),ends_at=self.out_shift.ends_at-timedelta(days=1))
        other_in=Shift.objects.create(organisation=self.org,branch=self.branch,site=self.site,
            starts_at=self.in_shift.starts_at-timedelta(days=1),ends_at=self.in_shift.ends_at-timedelta(days=1))
        outgoing=ShiftAssignment.objects.create(shift=other_shift,employee=self.outgoing_employee)
        incoming=ShiftAssignment.objects.create(shift=other_in,employee=self.incoming_employee)
        second=ShiftHandover.objects.create(organisation=self.org,branch=self.branch,site=self.site,
            outgoing=outgoing,incoming=incoming,initiated_by=self.outgoing_user,receiver=self.incoming_user,
            outgoing_summary="Synthetic independent overdue briefing.",status="pending_receiver",
            receiver_followup_due_at=now-timedelta(minutes=1))
        now=timezone.now()
        first=scan_handover_reminder_batch(now,limit=1)
        self.assertEqual(first,{"processed":1,"created":1,"cycle_complete":False})
        state=ScanCheckpoint.objects.get(pk="handover-reminders")
        self.assertEqual(state.cursor,original.pk)
        self.assertEqual(state.ceiling,second.pk)
        next_batch=scan_handover_reminder_batch(now,limit=1)
        self.assertEqual(next_batch,{"processed":1,"created":1,"cycle_complete":True})
        self.assertEqual(HandoverReminder.objects.count(),2)
        state.refresh_from_db()
        self.assertIsNone(state.cutoff)
        self.assertEqual(state.cursor,0)
        self.assertEqual(scan_handover_reminder_batch(now,limit=100)["created"],0)
        self.assertEqual(HandoverReminder.objects.count(),2)

    def test_malformed_handover_scope_hidden_from_register_export_and_decisions(self):
        import csv
        import io
        h=self.make()
        # Simulate corrupt imported history rather than a supported API write.
        ShiftHandover.objects.filter(pk=h.pk).update(incoming=self.sibling_assignment)
        for user in (self.manager,self.hq,self.outgoing_user,self.incoming_user,self.bad_guard):
            self.api.force_authenticate(user=user)
            self.assertEqual(self.api.get("/api/v1/shift-handovers/").data["total"],0)
            self.assertEqual(self.act(h.pk).status_code,404)
        self.api.force_authenticate(user=self.hq)
        response=self.api.get("/api/v1/shift-handovers/export/")
        self.assertEqual(response.status_code,200)
        self.assertEqual(len(list(csv.reader(io.StringIO(response.content.decode())))),1)
        h.refresh_from_db()
        self.assertEqual(h.status,"pending_receiver")
