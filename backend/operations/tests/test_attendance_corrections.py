"""Independent, branch-scoped attendance correction and non-destructive audit tests."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from operations.models import (
    AccessGrant, AttendanceCorrection, AuditEvent, Branch, Client, Employee,
    Organisation, Region, Shift, ShiftAssignment, Site,
)


class AttendanceCorrectionTests(TestCase):
    def setUp(self):
        cache.clear()
        User = get_user_model()
        self.org = Organisation.objects.create(name="Trial Security", slug="trial-security")
        self.other_org = Organisation.objects.create(name="Other Security", slug="other-security")
        self.branch = Branch.objects.create(organisation=self.org, code="ACC", name="Accra")
        self.sibling_branch = Branch.objects.create(organisation=self.org, code="TKD", name="Takoradi")
        self.region = Region.objects.create(organisation=self.org, code="GA", name="Greater Accra")
        client = Client.objects.create(organisation=self.org, branch=self.branch, name="Office")
        site = Site.objects.create(organisation=self.org, branch=self.branch,
                                   region=self.region, client=client, code="S01", name="Gate")
        self.guard = User.objects.create_user("correction-guard", password="test-only")
        self.other_guard = User.objects.create_user("correction-guard-two", password="test-only")
        self.manager = User.objects.create_user("correction-supervisor", password="test-only")
        self.sibling = User.objects.create_user("correction-sibling-supervisor", password="test-only")
        self.hq = User.objects.create_user("correction-hq", password="test-only")
        self.site_grant = User.objects.create_user("correction-site-scope", password="test-only")
        self.officer = Employee.objects.create(organisation=self.org, branch=self.branch,
            user=self.guard, employee_number="COR-G1", first_name="Kwame", last_name="Test",
            role=Employee.Role.GUARD)
        self.other_officer = Employee.objects.create(organisation=self.org, branch=self.branch,
            user=self.other_guard, employee_number="COR-G2", first_name="Ama", last_name="Test",
            role=Employee.Role.GUARD)
        AccessGrant.objects.create(user=self.guard, organisation=self.org, branch=self.branch, role="guard")
        AccessGrant.objects.create(user=self.other_guard, organisation=self.org, branch=self.branch, role="guard")
        AccessGrant.objects.create(user=self.manager, organisation=self.org, branch=self.branch, role="supervisor")
        AccessGrant.objects.create(user=self.sibling, organisation=self.org,
                                   branch=self.sibling_branch, role="supervisor")
        AccessGrant.objects.create(user=self.hq, organisation=self.org, role="hr")
        AccessGrant.objects.create(user=self.site_grant, organisation=self.org, site=site, role="supervisor")
        now = timezone.now()
        self.shift = Shift.objects.create(organisation=self.org, branch=self.branch,
            site=site, starts_at=now-timedelta(hours=3), ends_at=now+timedelta(hours=5))
        self.assignment = ShiftAssignment.objects.create(shift=self.shift, employee=self.officer)
        self.other_assignment = ShiftAssignment.objects.create(shift=self.shift, employee=self.other_officer)
        self.api = APIClient()
        self.api.force_authenticate(user=self.guard)

    def request_payload(self, **overrides):
        payload = {
            "assignment_id": self.assignment.pk,
            "reason": "My shift check-in was missed during a network interruption.",
            "attendance": "late",
            "check_in": (self.shift.starts_at+timedelta(minutes=25)).isoformat(),
            "check_out": None,
        }
        payload.update(overrides)
        return payload

    def request(self, **overrides):
        return self.api.post("/api/v1/attendance/corrections/",
                             self.request_payload(**overrides), format="json")

    def decide(self, item, action="approve", note="Checked handwritten duty register with the supervisor."):
        return self.api.post(f"/api/v1/attendance/corrections/{item.pk}/decision/",
                             {"action": action, "note": note}, format="json")

    def test_officer_request_never_changes_attendance_before_review(self):
        result = self.request()
        self.assertEqual(result.status_code, 201, result.data)
        self.assertEqual(result.data["correction"]["status"], "pending")
        self.assignment.refresh_from_db()
        self.assertIsNone(self.assignment.check_in)
        self.assertEqual(self.assignment.attendance, "scheduled")
        item = AttendanceCorrection.objects.get()
        self.assertEqual(item.original_attendance, "scheduled")
        self.assertEqual(item.proposed_attendance, "late")
        self.assertEqual(AuditEvent.objects.filter(action="attendance_correction_requested").count(), 1)
        self.assertEqual(self.request().status_code, 409)

    def test_independent_supervisor_approval_records_old_new_and_no_payroll(self):
        self.assertEqual(self.request().status_code, 201)
        item = AttendanceCorrection.objects.get()
        self.api.force_authenticate(user=self.manager)
        approved = self.decide(item)
        self.assertEqual(approved.status_code, 200, approved.data)
        self.assignment.refresh_from_db()
        self.assertEqual(self.assignment.attendance, "late")
        self.assertEqual(self.assignment.check_in, item.proposed_check_in)
        item.refresh_from_db()
        self.assertEqual(item.status, "approved")
        self.assertEqual(item.reviewed_by_id, self.manager.pk)
        self.assertEqual(self.decide(item).status_code, 409)
        event = AuditEvent.objects.get(action="attendance_correction_approved")
        self.assertEqual(event.changes["original"]["attendance"], "scheduled")
        self.assertEqual(event.changes["proposed"]["attendance"], "late")
        self.assertIs(event.changes["automatic_payroll_adjustment"], False)

    def test_rejection_keeps_original_record_untouched(self):
        self.request()
        item = AttendanceCorrection.objects.get()
        self.api.force_authenticate(user=self.manager)
        self.assertEqual(self.decide(item, action="reject").status_code, 200)
        self.assignment.refresh_from_db()
        self.assertEqual(self.assignment.attendance, "scheduled")
        self.assertIsNone(self.assignment.check_in)
        self.assertEqual(AttendanceCorrection.objects.get().status, "rejected")

    def test_no_approval_by_requester_even_with_supervisor_grant(self):
        self.request()
        AccessGrant.objects.create(user=self.guard, organisation=self.org,
                                   branch=self.branch, role="supervisor")
        item = AttendanceCorrection.objects.get()
        self.assertEqual(self.decide(item).status_code, 403)

    def test_cross_officer_and_branch_access_denied(self):
        self.assertEqual(self.request(assignment_id=self.other_assignment.pk).status_code, 404)
        self.request()
        item = AttendanceCorrection.objects.get()
        self.api.force_authenticate(user=self.sibling)
        self.assertEqual(self.api.get("/api/v1/attendance/corrections/").data["results"], [])
        self.assertEqual(self.decide(item).status_code, 404)
        self.api.force_authenticate(user=self.site_grant)
        # Out-of-scope records are hidden rather than confirming their existence.
        self.assertEqual(self.decide(item).status_code, 404)
        self.api.force_authenticate(user=self.other_guard)
        self.assertEqual(self.decide(item).status_code, 404)

    def test_submission_queryset_does_not_lock_nullable_branch_join(self):
        # PostgreSQL refuses FOR UPDATE on nullable outer-joined branch.
        from pathlib import Path
        source=Path(__file__).resolve().parents[1].joinpath(
            "attendance_correction_views.py").read_text()
        self.assertIn('.select_related("shift", "shift__site", "employee")', source)
        self.assertNotIn(
            '.select_related("shift", "shift__branch", "shift__site", "employee")',
            source,
        )

    def test_hq_hr_can_review_scoped_company(self):
        self.request()
        item = AttendanceCorrection.objects.get()
        self.api.force_authenticate(user=self.hq)
        response = self.api.get(f"/api/v1/attendance/corrections/?organisation={self.org.pk}&status=all")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["results"]), 1)
        self.assertEqual(self.decide(item).status_code, 200)

    def test_officer_can_see_only_own_requests(self):
        self.request()
        self.api.force_authenticate(user=self.other_guard)
        self.assertEqual(self.api.get("/api/v1/attendance/corrections/?status=all").data["results"], [])
        self.assertEqual(self.api.get("/api/v1/attendance/corrections/?status=invalid").status_code, 400)
        self.assertEqual(self.api.get("/api/v1/attendance/corrections/?organisation=bad").status_code, 400)

    def test_stale_approval_cannot_overwrite_new_check_in(self):
        self.request()
        item = AttendanceCorrection.objects.get()
        self.assignment.check_in = timezone.now()
        self.assignment.attendance = "late"
        self.assignment.save(update_fields=["check_in", "attendance"])
        self.api.force_authenticate(user=self.manager)
        self.assertEqual(self.decide(item).status_code, 409)
        item.refresh_from_db()
        self.assertEqual(item.status, "pending")
        self.assignment.refresh_from_db()
        self.assertNotEqual(self.assignment.check_in, item.proposed_check_in)

    def test_absence_claim_requires_no_timestamps_and_review(self):
        self.assertEqual(self.request(attendance="absent", check_in=None).status_code, 201)
        item = AttendanceCorrection.objects.get()
        self.api.force_authenticate(user=self.manager)
        self.assertEqual(self.decide(item).status_code, 200)
        self.assignment.refresh_from_db()
        self.assertEqual(self.assignment.attendance, "absent")
        self.assertIsNone(self.assignment.check_in)

    def test_bad_future_timezone_and_inconsistent_status_rejected(self):
        self.assertEqual(self.request(check_in="2026-01-01T12:30:00").status_code, 400)
        self.assertEqual(self.request(check_in=(self.shift.ends_at+timedelta(hours=1)).isoformat()).status_code, 400)
        self.assertEqual(self.request(attendance="present").status_code, 400)
        self.assertEqual(self.request(attendance="absent", check_in=self.request_payload()["check_in"]).status_code, 400)
        self.assertEqual(AttendanceCorrection.objects.count(), 0)

    def test_requests_after_14_day_window_are_refused(self):
        self.shift.starts_at=timezone.now()-timedelta(days=17)
        self.shift.ends_at=timezone.now()-timedelta(days=16)
        self.shift.save(update_fields=["starts_at","ends_at"])
        result=self.request(check_in=(self.shift.starts_at+timedelta(minutes=25)).isoformat())
        self.assertEqual(result.status_code,409)
        self.assertEqual(AttendanceCorrection.objects.count(),0)

    def test_grant_revocation_blocks_submission_and_review(self):
        AccessGrant.objects.filter(user=self.guard).delete()
        self.assertEqual(self.request().status_code, 403)
        AccessGrant.objects.create(user=self.guard, organisation=self.org, branch=self.branch, role="guard")
        self.request()
        item=AttendanceCorrection.objects.get()
        AccessGrant.objects.filter(user=self.manager).delete()
        self.api.force_authenticate(user=self.manager)
        self.assertEqual(self.decide(item).status_code, 404)

    def test_inactive_user_and_invalid_action_or_note(self):
        self.request()
        item=AttendanceCorrection.objects.get()
        self.api.force_authenticate(user=self.manager)
        self.assertEqual(self.decide(item, action="archive").status_code,400)
        self.assertEqual(self.decide(item, note="short").status_code,400)
        self.manager.is_active=False
        self.manager.save(update_fields=["is_active"])
        self.assertEqual(self.decide(item).status_code, 403)
