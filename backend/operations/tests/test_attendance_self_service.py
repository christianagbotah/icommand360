from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from operations.models import (
    AccessGrant, AuditEvent, Branch, Client, Employee, Organisation,
    Region, Shift, ShiftAssignment, Site,
)


class OwnDutyAttendanceTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.org = Organisation.objects.create(name="Example Service", slug="example-service")
        self.branch = Branch.objects.create(organisation=self.org, code="ACC", name="Accra branch")
        self.region = Region.objects.create(organisation=self.org, code="GA", name="Greater Accra")
        self.client = Client.objects.create(organisation=self.org, branch=self.branch, name="Test Client")
        self.site = Site.objects.create(organisation=self.org, branch=self.branch,
                                        client=self.client, region=self.region,
                                        code="S01", name="Training security post")
        self.user = User.objects.create_user(username="guard1", password="test-only-secret")
        self.other = User.objects.create_user(username="guard2", password="test-only-secret")
        self.employee = Employee.objects.create(organisation=self.org, branch=self.branch,
                                                 user=self.user, employee_number="G01",
                                                 first_name="One", last_name="Guard")
        self.other_employee = Employee.objects.create(organisation=self.org, branch=self.branch,
                                                       user=self.other, employee_number="G02",
                                                       first_name="Other", last_name="Guard")
        self.grant = AccessGrant.objects.create(user=self.user, organisation=self.org, branch=self.branch, role="guard")
        AccessGrant.objects.create(user=self.other, organisation=self.org, branch=self.branch, role="guard")
        self.now = timezone.now()
        self.shift = Shift.objects.create(organisation=self.org, branch=self.branch, site=self.site,
                                          starts_at=self.now + timedelta(minutes=10),
                                          ends_at=self.now + timedelta(hours=8))
        self.record = ShiftAssignment.objects.create(shift=self.shift, employee=self.employee)
        self.other_record = ShiftAssignment.objects.create(shift=self.shift, employee=self.other_employee)
        self.api = APIClient()
        self.api.force_authenticate(user=self.user)

    def action(self, kind, record=None):
        pk = record.pk if record is not None else self.record.pk
        return self.api.post(f"/api/v1/my-shifts/{pk}/{kind}/", {}, format="json")

    def test_successful_self_attested_checkin_and_checkout_audited(self):
        started = self.action("check-in")
        self.assertEqual(started.status_code, 200, started.data)
        self.assertEqual(started.data["verification"], "self_attested_only")
        self.record.refresh_from_db()
        self.assertEqual(self.record.attendance, ShiftAssignment.Attendance.PRESENT)
        self.assertIsNotNone(self.record.check_in)
        self.assertEqual(self.action("check-in").status_code, 409)
        finished = self.action("check-out")
        self.assertEqual(finished.status_code, 200, finished.data)
        self.record.refresh_from_db()
        self.assertIsNotNone(self.record.check_out)
        self.assertLess(self.record.check_in, self.record.check_out)
        self.assertEqual(self.action("check-out").status_code, 409)
        self.assertEqual(list(AuditEvent.objects.filter(
            actor=self.user, resource_id=str(self.record.pk)).values_list("action", flat=True)),
            ["self_check_out", "self_check_in"])

    def test_cannot_check_out_before_checkin(self):
        self.assertEqual(self.action("check-out").status_code, 409)

    def test_cross_officer_access_is_hidden(self):
        self.assertEqual(self.action("check-in", self.other_record).status_code, 404)
        self.assertIsNone(ShiftAssignment.objects.get(pk=self.other_record.pk).check_in)

    def test_no_grant_after_revoke_cannot_attest(self):
        self.grant.delete()
        self.assertEqual(self.action("check-in").status_code, 403)

    def test_not_yet_due_or_expired_duty_cannot_checkin(self):
        with patch("operations.attendance_views.timezone.now", return_value=self.shift.starts_at - timedelta(minutes=61)):
            self.assertEqual(self.action("check-in").status_code, 409)
        with patch("operations.attendance_views.timezone.now", return_value=self.shift.ends_at + timedelta(seconds=1)):
            self.assertEqual(self.action("check-in").status_code, 409)

    def test_late_attendance_and_checkout_deadline(self):
        with patch("operations.attendance_views.timezone.now", return_value=self.shift.starts_at + timedelta(minutes=20)):
            self.assertEqual(self.action("check-in").status_code, 200)
        self.record.refresh_from_db()
        self.assertEqual(self.record.attendance, ShiftAssignment.Attendance.LATE)
        with patch("operations.attendance_views.timezone.now", return_value=self.shift.ends_at + timedelta(hours=13)):
            self.assertEqual(self.action("check-out").status_code, 409)

    def test_absent_or_inactive_employee_denied(self):
        self.record.attendance = ShiftAssignment.Attendance.ABSENT
        self.record.save()
        self.assertEqual(self.action("check-in").status_code, 409)
        self.record.attendance = ShiftAssignment.Attendance.SCHEDULED
        self.record.save()
        self.employee.status = Employee.Status.SUSPENDED
        self.employee.save()
        self.assertEqual(self.action("check-in").status_code, 403)

    def test_unsupported_action_fails(self):
        self.assertEqual(self.action("delete").status_code, 404)

    def test_roster_and_attestation_require_live_guard_role_and_exact_branch(self):
        self.assertEqual(len(self.api.get("/api/v1/my-shifts/").data), 1)
        self.grant.delete()
        AccessGrant.objects.create(user=self.user, organisation=self.org, branch=self.branch, role="hr")
        self.assertEqual(self.api.get("/api/v1/my-shifts/").data, [])
        self.assertEqual(self.action("check-in").status_code, 403)
        AccessGrant.objects.create(user=self.user, organisation=self.org, role="guard")
        self.assertEqual(self.api.get("/api/v1/my-shifts/").data, [])
        self.assertEqual(self.action("check-in").status_code, 403)

    def test_inactive_branch_hides_roster_and_blocks_attestation(self):
        self.branch.status = "inactive"
        self.branch.save(update_fields=["status"])
        self.assertEqual(self.api.get("/api/v1/my-shifts/").data, [])
        self.assertEqual(self.action("check-in").status_code, 403)

    def test_signed_delayed_duty_receipt_is_idempotent_and_never_changes_attendance(self):
        from operations.models import OfflineDutyReceipt
        ticket = self.api.post("/api/v1/offline-duty/prepare/", {"kind":"duty","target_id":self.record.pk,"action":"check-in"}, format="json")
        self.assertEqual(ticket.status_code,201,ticket.data)
        body={"ticket":ticket.data["ticket"],"claimed_at":timezone.now().isoformat()}
        self.api.force_authenticate(user=self.other)
        self.assertEqual(self.api.post("/api/v1/offline-duty/sync/",body,format="json").status_code,404)
        self.api.force_authenticate(user=self.user)
        result=self.api.post("/api/v1/offline-duty/sync/",body,format="json")
        self.assertEqual(result.status_code,201,result.data)
        replay=self.api.post("/api/v1/offline-duty/sync/",body,format="json")
        self.assertEqual(replay.status_code,200,replay.data)
        self.assertTrue(replay.data["replayed"])
        self.assertEqual(OfflineDutyReceipt.objects.count(),1)
        self.record.refresh_from_db()
        self.assertIsNone(self.record.check_in)
        self.assertEqual(self.api.post("/api/v1/offline-duty/sync/",{**body,"ticket":body["ticket"]+"x"},format="json").status_code,400)
        self.assertEqual(self.api.post("/api/v1/offline-duty/sync/",{**body,"claimed_at":timezone.now().isoformat()},format="json").status_code,409)
        self.grant.delete()
        self.assertEqual(self.api.post("/api/v1/offline-duty/sync/",body,format="json").status_code,409)

    def test_delayed_conflict_review_does_not_rewrite_online_timestamp(self):
        from operations.models import OfflineDutyReceipt
        ticket=self.api.post("/api/v1/offline-duty/prepare/",{"kind":"duty","target_id":self.record.pk,"action":"check-in"},format="json")
        self.assertEqual(ticket.status_code,201,ticket.data)
        body={"ticket":ticket.data["ticket"],"claimed_at":timezone.now().isoformat()}
        self.assertEqual(self.action("check-in").status_code,200)
        self.record.refresh_from_db()
        recorded=self.record.check_in
        receipt=self.api.post("/api/v1/offline-duty/sync/",body,format="json")
        self.assertEqual(receipt.status_code,201,receipt.data)
        self.assertTrue(receipt.data["receipt"]["conflict"])
        item=OfflineDutyReceipt.objects.get()
        AccessGrant.objects.create(user=self.user,organisation=self.org,branch=self.branch,role="supervisor")
        path=f"/api/v1/offline-duty/review/{item.pk}/"
        data={"action":"acknowledge","note":"Independent review of delayed self-report."}
        self.assertEqual(self.api.post(path,data,format="json").status_code,403)
        AccessGrant.objects.create(user=self.other,organisation=self.org,branch=self.branch,role="supervisor")
        self.api.force_authenticate(user=self.other)
        self.assertEqual(self.api.post(path,data,format="json").status_code,200)
        self.record.refresh_from_db()
        self.assertEqual(self.record.check_in,recorded)
