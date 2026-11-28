"""Independent, branch-scoped attendance correction and non-destructive audit tests."""
from datetime import timedelta
import uuid
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from operations.models import (
    AccessGrant, AttendanceCorrection, AuditEvent, Branch, Client, Employee,
    Organisation, Region, Shift, ShiftAssignment, Site, PayrollRun, Payslip, PayrollAdjustmentProposal,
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
        queue=self.api.get("/api/v1/attendance/corrections/?status=all&limit=1")
        self.assertEqual(queue.status_code, 200, queue.data)
        self.assertEqual(queue.data["summary"],
                         {"pending": 0, "approved": 1, "rejected": 0, "all": 1})
        self.assertFalse(queue.data["results"][0]["stale_source"])
        self.assertFalse(queue.data["results"][0]["can_review"])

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

    def test_paginated_scoped_review_totals_are_not_limited_to_first_page(self):
        self.assertEqual(self.request().status_code, 201)
        self.api.force_authenticate(user=self.other_guard)
        other=self.request(assignment_id=self.other_assignment.pk)
        self.assertEqual(other.status_code, 201, other.data)
        self.api.force_authenticate(user=self.manager)
        first=self.api.get("/api/v1/attendance/corrections/?status=all&limit=1&offset=0")
        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(first.data["total"], 2)
        self.assertEqual(first.data["summary"],
                         {"pending": 2, "approved": 0, "rejected": 0, "all": 2})
        self.assertEqual(len(first.data["results"]), 1)
        self.assertTrue(first.data["results"][0]["can_review"])
        self.assertTrue(first.data["has_more"])
        self.assertEqual(first.data["next_offset"], 1)
        second=self.api.get("/api/v1/attendance/corrections/?status=all&limit=1&offset=1")
        self.assertEqual(second.status_code, 200, second.data)
        self.assertEqual(len(second.data["results"]), 1)
        self.assertNotEqual(first.data["results"][0]["id"], second.data["results"][0]["id"])
        self.assertFalse(second.data["has_more"])
        self.assertIsNone(second.data["next_offset"])
        self.api.force_authenticate(user=self.sibling)
        hidden=self.api.get("/api/v1/attendance/corrections/?status=all")
        self.assertEqual(hidden.data["summary"]["all"], 0)
        self.assertEqual(hidden.data["total"], 0)
        self.api.force_authenticate(user=self.guard)
        self.assertEqual(self.api.get("/api/v1/attendance/corrections/?status=all")
                         .data["summary"]["all"], 1)
        AccessGrant.objects.create(user=self.guard, organisation=self.org,
                                   branch=self.branch, role="supervisor")
        own=self.api.get("/api/v1/attendance/corrections/?status=all")
        self.assertEqual(own.data["summary"]["all"], 2)
        own_row=next(row for row in own.data["results"]
                     if row["requested_by"] == self.guard.pk)
        self.assertFalse(own_row["can_review"])

    def test_invalid_review_pagination_is_rejected_without_leaking_records(self):
        for suffix in ("limit=0", "limit=101", "limit=abc", "offset=-1",
                       "offset=10001", "offset=1e5", "offset=１", "limit=25%20"):
            response=self.api.get("/api/v1/attendance/corrections/?"+suffix)
            self.assertEqual(response.status_code, 400, suffix)

    def test_stale_request_can_be_independently_rejected_without_touching_duty(self):
        self.assertEqual(self.request().status_code, 201)
        item=AttendanceCorrection.objects.get()
        later=timezone.now()
        self.assignment.check_in=later
        self.assignment.attendance="late"
        self.assignment.save(update_fields=["check_in", "attendance"])
        self.api.force_authenticate(user=self.manager)
        queue=self.api.get("/api/v1/attendance/corrections/?status=pending")
        self.assertTrue(queue.data["results"][0]["stale_source"])
        self.assertTrue(queue.data["results"][0]["can_review"])
        self.assertEqual(self.decide(item, "approve").status_code, 409)
        rejected=self.decide(item, "reject",
                             "Roster was independently updated; the old claim is superseded.")
        self.assertEqual(rejected.status_code, 200, rejected.data)
        self.assignment.refresh_from_db()
        self.assertEqual(self.assignment.check_in, later)
        self.assertEqual(self.assignment.attendance, "late")
        item.refresh_from_db()
        self.assertEqual(item.status, "rejected")
        event=AuditEvent.objects.get(action="attendance_correction_rejected")
        self.assertTrue(event.changes["source_was_stale_at_review"])
        self.assertEqual(event.changes["recorded_source_at_review"]["attendance"], "late")
        self.assertFalse(event.changes["automatic_payroll_adjustment"])
        self.api.force_authenticate(user=self.guard)
        replacement=self.request(attendance="absent", check_in=None, check_out=None)
        self.assertEqual(replacement.status_code, 201, replacement.data)
        self.assertEqual(AttendanceCorrection.objects.filter(status="pending").count(), 1)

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

    def test_revoked_guard_cannot_read_historical_correction_or_approve_stale_claim(self):
        self.assertEqual(self.request().status_code, 201)
        item = AttendanceCorrection.objects.get()
        AccessGrant.objects.filter(user=self.guard, role="guard").delete()
        self.assertEqual(self.api.get("/api/v1/attendance/corrections/?status=all").data["total"], 0)
        self.api.force_authenticate(user=self.manager)
        self.assertEqual(self.api.get("/api/v1/attendance/corrections/?status=all").data["total"], 1)
        self.assertEqual(self.decide(item).status_code, 409)
        self.assertEqual(self.decide(item, action="reject").status_code, 200)
        self.assignment.refresh_from_db()
        self.assertEqual(self.assignment.attendance, "scheduled")

    def test_reassigned_employee_cannot_read_previous_users_claim(self):
        self.assertEqual(self.request().status_code, 201)
        item = AttendanceCorrection.objects.get()
        self.officer.user = None
        self.officer.save(update_fields=["user"])
        self.assertEqual(self.api.get("/api/v1/attendance/corrections/?status=all").data["total"], 0)
        self.api.force_authenticate(user=self.manager)
        self.assertEqual(self.decide(item).status_code, 409)
        self.assertEqual(self.decide(item, action="reject").status_code, 200)

    def test_review_internal_audit_reference_exact_duty_and_scope(self):
        self.assertEqual(self.request().status_code, 201)
        correction = AttendanceCorrection.objects.get()
        event = AuditEvent.objects.create(organisation=self.org, actor=self.guard,
            resource="ShiftAssignment", resource_id=str(self.assignment.pk), action="self_check_in",
            changes={"shift_id": self.shift.pk, "site_id": self.shift.site_id, "branch_id": self.branch.pk})
        unrelated = AuditEvent.objects.create(organisation=self.org, actor=self.other_guard,
            resource="ShiftAssignment", resource_id=str(self.other_assignment.pk), action="self_check_in",
            changes={"shift_id": self.shift.pk, "site_id": self.shift.site_id, "branch_id": self.branch.pk})
        path = f"/api/v1/attendance/corrections/{correction.pk}/evidence/"
        self.assertEqual(self.api.get(path).status_code, 404)
        self.api.force_authenticate(user=self.sibling)
        self.assertEqual(self.api.get(path).status_code, 404)
        self.api.force_authenticate(user=self.manager)
        result = self.api.get(path)
        self.assertEqual(result.status_code, 200)
        self.assertEqual([x["id"] for x in result.data["results"]], [event.pk])
        decision = f"/api/v1/attendance/corrections/{correction.pk}/decision/"
        data = {"action": "approve", "note": "Reviewed internal timestamp audit only."}
        for ids in ([unrelated.pk], [event.pk, event.pk], ["https://example.invalid/evidence"]):
            self.assertEqual(self.api.post(decision, {**data, "evidence_event_ids": ids}, format="json").status_code, 400)
        self.assertEqual(self.api.post(decision, {**data, "evidence_event_ids": [event.pk]}, format="json").status_code, 200)
        self.assertEqual(self.api.get(path).data["reviewed_evidence_ids"], [event.pk])
        audit = AuditEvent.objects.get(action="attendance_correction_approved")
        self.assertFalse(audit.changes["automatic_payroll_adjustment"])
        self.assertFalse(audit.changes["physical_presence_verified"])

    def test_corrupt_cross_company_management_grant_fails_closed(self):
        self.assertEqual(self.request().status_code, 201)
        item = AttendanceCorrection.objects.get()
        AccessGrant.objects.filter(user=self.sibling).delete()
        # Simulate an imported invalid legacy grant; ORM create bypasses clean().
        AccessGrant.objects.create(user=self.sibling, organisation=self.other_org,
                                   branch=self.branch, role="supervisor")
        self.api.force_authenticate(user=self.sibling)
        response = self.api.get("/api/v1/attendance/corrections/?status=all")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["total"], 0)
        self.assertEqual(self.decide(item).status_code, 404)

    def test_review_inbox_overdue_counts_scope_and_independent_review(self):
        self.assertEqual(self.request().status_code,201)
        item=AttendanceCorrection.objects.get()
        AttendanceCorrection.objects.filter(pk=item.pk).update(created_at=timezone.now()-timedelta(hours=3))
        endpoint="/api/v1/attendance/review-inbox/"
        self.assertEqual(self.api.get(endpoint).status_code,403)
        self.api.force_authenticate(user=self.sibling)
        self.assertEqual(self.api.get(endpoint).data["total"],0)
        self.api.force_authenticate(user=self.manager)
        before=AuditEvent.objects.count()
        result=self.api.get(endpoint)
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(result.data["summary"]["corrections_overdue"],1)
        self.assertEqual(result.data["results"][0]["id"],item.pk)
        self.assertEqual(result["Cache-Control"],"private, no-store")
        self.assertEqual(AuditEvent.objects.count(),before)
        self.assertEqual(self.decide(item,action="reject").status_code,200)
        self.assertEqual(self.api.get(endpoint).data["total"],0)
        self.assertEqual(self.api.get(endpoint+"?page=0").status_code,400)

    def _payroll_proposal_fixture(self):
        from zoneinfo import ZoneInfo
        now=timezone.now()
        # Ended duty in one Ghana calendar month, always inside the 14-day correction window.
        end=(now.astimezone(ZoneInfo("Africa/Accra"))-timedelta(days=1)).replace(hour=12,minute=0,second=0,microsecond=0)
        self.shift.starts_at=end-timedelta(hours=8);self.shift.ends_at=end
        self.shift.save(update_fields=["starts_at","ends_at"])
        result=self.request(check_in=(self.shift.starts_at+timedelta(minutes=25)).isoformat(),
            check_out=self.shift.ends_at.isoformat())
        self.assertEqual(result.status_code,201,result.data)
        item=AttendanceCorrection.objects.get()
        self.api.force_authenticate(user=self.manager)
        result=self.decide(item)
        self.assertEqual(result.status_code,200,result.data)
        run=PayrollRun.objects.create(organisation=self.org,branch=self.branch,
            period_month=self.shift.starts_at.astimezone(ZoneInfo("Africa/Accra")).date().replace(day=1))
        slip=Payslip.objects.create(payroll_run=run,employee=self.officer,basic=Decimal("1000.00"),
            allowances=Decimal("100.00"),deductions=Decimal("50.00"),net_pay=Decimal("1050.00"))
        reviewer=get_user_model().objects.create_user("payroll-hr-review")
        finance=get_user_model().objects.create_user("payroll-finance-review")
        AccessGrant.objects.create(user=reviewer,organisation=self.org,branch=self.branch,role="hr")
        AccessGrant.objects.create(user=finance,organisation=self.org,role="finance")
        self.api.force_authenticate(user=self.hq)
        root="/api/v1/payroll/adjustment-proposals/"
        payload={"correction":item.pk,"direction":"increase","amount":"25.50",
            "reason":"Synthetic proposal to reconcile corrected attendance.","submission_id":str(uuid.uuid4())}
        return root,payload,slip,reviewer,finance

    def test_payroll_proposal_requires_independent_hr_and_finance_and_never_posts(self):
        root,payload,slip,reviewer,finance=self._payroll_proposal_fixture()
        first=self.api.post(root,payload,format="json")
        self.assertEqual(first.status_code,201,first.data)
        self.assertTrue(self.api.post(root,payload,format="json").data["replayed"])
        self.assertEqual(self.api.post(root,{**payload,"amount":"25.51"},format="json").status_code,409)
        decision=f"{root}{first.data['id']}/decision/"
        review={"action":"review","note":"Independent synthetic payroll reconciliation."}
        self.assertEqual(self.api.post(decision,review,format="json").status_code,403)
        self.api.force_authenticate(user=finance)
        self.assertEqual(self.api.post(decision,review,format="json").status_code,403)
        self.api.force_authenticate(user=self.sibling)
        self.assertEqual(self.api.get(root).data["total"],0)
        self.assertEqual(self.api.post(decision,review,format="json").status_code,404)
        self.api.force_authenticate(user=reviewer)
        second=self.api.post(decision,review,format="json")
        self.assertEqual(second.status_code,200,second.data)
        self.assertEqual(second.data["state"],"pending_finance")
        self.assertEqual(self.api.post(decision,review,format="json").status_code,403)
        self.api.force_authenticate(user=finance)
        third=self.api.post(decision,review,format="json")
        self.assertEqual(third.status_code,200,third.data)
        self.assertEqual(third.data["state"],"reviewed")
        self.assertFalse(third.data["posted"])
        slip.refresh_from_db()
        self.assertEqual(slip.net_pay,Decimal("1050.00"))
        self.assertEqual(slip.payroll_run.status,"draft")
        self.assertEqual(PayrollAdjustmentProposal.objects.count(),1)

    def test_payroll_proposal_stale_draft_and_out_of_range_amount(self):
        root,payload,slip,reviewer,finance=self._payroll_proposal_fixture()
        self.assertEqual(self.api.post(root,{**payload,"direction":"decrease","amount":"1050.01"},format="json").status_code,409)
        first=self.api.post(root,payload,format="json")
        self.assertEqual(first.status_code,201,first.data)
        slip.basic+=Decimal("1.00");slip.net_pay+=Decimal("1.00")
        slip.save(update_fields=["basic","net_pay"])
        self.api.force_authenticate(user=reviewer)
        path=f"{root}{first.data['id']}/decision/"
        self.assertEqual(self.api.post(path,{"action":"review","note":"Check changed payslip arithmetic."},format="json").status_code,409)
        self.assertEqual(self.api.post(path,{"action":"reject","note":"Draft changed; reopen reconciliation."},format="json").status_code,200)
        self.assertEqual(PayrollAdjustmentProposal.objects.get().state,"rejected")
        slip.refresh_from_db()
        self.assertEqual(slip.net_pay,Decimal("1051.00"))

    def test_payroll_amount_cap_includes_other_duties_on_same_payslip(self):
        root,payload,slip,reviewer,finance=self._payroll_proposal_fixture()
        first=self.api.post(root,{**payload,"direction":"decrease","amount":"800.00"},format="json")
        self.assertEqual(first.status_code,201,first.data)
        shift=Shift.objects.create(organisation=self.org,branch=self.branch,site=self.shift.site,
            starts_at=self.shift.starts_at-timedelta(minutes=30),ends_at=self.shift.ends_at-timedelta(minutes=30))
        assignment=ShiftAssignment.objects.create(shift=shift,employee=self.officer,attendance="late",
            check_in=shift.starts_at+timedelta(minutes=25),check_out=shift.ends_at)
        # Synthetic independently reviewed correction fixture; no live payroll values.
        correction=AttendanceCorrection.objects.create(assignment=assignment,requested_by=self.guard,
            reason="Synthetic second duty correction.",proposed_attendance="late",
            proposed_check_in=assignment.check_in,proposed_check_out=assignment.check_out,
            original_attendance="scheduled",status="approved",reviewed_by=self.manager,
            reviewed_at=timezone.now(),review_note="Synthetic independent attendance review.")
        second={**payload,"correction":correction.pk,"submission_id":str(uuid.uuid4()),
            "direction":"decrease","amount":"250.01"}
        self.assertEqual(self.api.post(root,second,format="json").status_code,409)
        self.assertEqual(PayrollAdjustmentProposal.objects.count(),1)
        self.assertEqual(self.api.post(root,{**second,"amount":"250.00"},format="json").status_code,201)
        slip.refresh_from_db()
        self.assertEqual(slip.net_pay,Decimal("1050.00"))
