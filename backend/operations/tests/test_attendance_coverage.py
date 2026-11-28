"""Tenant-isolated, read-only supervisor duty timestamp exceptions."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from operations.models import (
    AccessGrant, AuditEvent, Branch, Client, Employee, Organisation,
    Region, Shift, ShiftAssignment, Site,
)


class AttendanceCoverageTests(TestCase):
    def setUp(self):
        users = get_user_model()
        self.org = Organisation.objects.create(name="Pilot Company", slug="pilot-coverage")
        self.other_org = Organisation.objects.create(name="Other Company", slug="other-coverage")
        self.branch = Branch.objects.create(organisation=self.org, code="A", name="Accra")
        self.other_branch = Branch.objects.create(organisation=self.org, code="T", name="Takoradi")
        region = Region.objects.create(organisation=self.org, code="G", name="Greater Accra")
        client = Client.objects.create(organisation=self.org, branch=self.branch, name="Client")
        self.site = Site.objects.create(organisation=self.org, branch=self.branch,
                                        region=region, client=client, code="S", name="Gate")
        self.manager = users.objects.create_user("coverage-manager")
        self.hq = users.objects.create_user("coverage-hq")
        self.outsider = users.objects.create_user("coverage-outsider")
        self.officer_user = users.objects.create_user("coverage-officer")
        self.site_manager = users.objects.create_user("coverage-site")
        self.other_company = users.objects.create_user("coverage-company")
        self.employee = Employee.objects.create(organisation=self.org, branch=self.branch,
            user=self.officer_user, employee_number="COV-1",
            first_name="Officer", last_name="Test", role=Employee.Role.GUARD)
        AccessGrant.objects.create(organisation=self.org, branch=self.branch,
                                   user=self.manager, role="supervisor")
        AccessGrant.objects.create(organisation=self.org, user=self.hq, role="operations")
        AccessGrant.objects.create(organisation=self.org, branch=self.other_branch,
                                   user=self.outsider, role="supervisor")
        AccessGrant.objects.create(organisation=self.org, branch=self.branch,
                                   user=self.officer_user, role="guard")
        AccessGrant.objects.create(organisation=self.org, site=self.site,
                                   user=self.site_manager, role="supervisor")
        AccessGrant.objects.create(organisation=self.other_org,
                                   user=self.other_company, role="executive")
        self.now = timezone.now()
        self.api = APIClient()
        self.api.force_authenticate(user=self.manager)

    def duty(self, age_days, duration_hours=3, attendance="scheduled", check_in=False,
             check_out=False):
        shift = Shift.objects.create(organisation=self.org, branch=self.branch,
            site=self.site, starts_at=self.now-timedelta(days=age_days),
            ends_at=self.now-timedelta(days=age_days)+timedelta(hours=duration_hours))
        return ShiftAssignment.objects.create(
            shift=shift, employee=self.employee, attendance=attendance,
            check_in=(shift.starts_at+timedelta(minutes=10)) if check_in else None,
            check_out=(shift.ends_at-timedelta(minutes=5)) if check_out else None
        )

    def read(self, suffix=""):
        return self.api.get("/api/v1/attendance/coverage/"+suffix)

    def test_missing_check_in_is_unconfirmed_not_declared_absent(self):
        self.duty(2)
        self.duty(3, attendance="absent")
        self.duty(4, attendance="present", check_in=True, check_out=True)
        result=self.read()
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["summary"],{
            "unconfirmed_check_in": 1, "overdue_check_out": 0, "all": 1
        })
        row=result.data["results"][0]
        self.assertEqual(row["exception_type"],"unconfirmed_check_in")
        self.assertEqual(row["attendance"], "scheduled")
        self.assertEqual(AuditEvent.objects.count(),0)
        self.assertEqual(ShiftAssignment.objects.filter(attendance="scheduled").count(),1)

    def test_overdue_checkout_waits_twelve_hours_after_shift_end(self):
        old=self.duty(3, attendance="present", check_in=True)
        self.duty(0.13, duration_hours=1, attendance="present", check_in=True)
        result=self.read()
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["total"],1)
        self.assertEqual(result.data["results"][0]["assignment_id"],old.pk)
        self.assertEqual(result.data["results"][0]["exception_type"],"overdue_check_out")

    def test_history_period_and_exact_scoped_pagination(self):
        newer=self.duty(2)
        older=self.duty(3, attendance="late", check_in=True)
        self.duty(20)
        first=self.read("?limit=1&offset=0")
        self.assertEqual(first.data["total"],2)
        self.assertEqual(first.data["summary"],{
            "unconfirmed_check_in":1, "overdue_check_out":1,"all":2
        })
        self.assertTrue(first.data["has_more"])
        self.assertEqual(first.data["results"][0]["assignment_id"],newer.pk)
        next_page=self.read("?limit=1&offset=1")
        self.assertEqual(next_page.data["results"][0]["assignment_id"],older.pk)
        self.assertFalse(next_page.data["has_more"])
        self.assertEqual(self.read("?window=30d").data["summary"]["all"],3)
        only_checkout=self.read("?status=overdue_check_out")
        self.assertEqual(only_checkout.data["total"],1)
        self.assertEqual(only_checkout.data["results"][0]["assignment_id"],older.pk)
        self.assertEqual(self.read("?status=unconfirmed_check_in").data["total"],1)
        self.assertEqual(self.read("?window=30d&branch=%d"%self.other_branch.pk).data["total"],0)

    def test_branch_isolation_and_revoked_grants(self):
        self.duty(2)
        self.api.force_authenticate(user=self.outsider)
        self.assertEqual(self.read().data["summary"]["all"],0)
        self.api.force_authenticate(user=self.hq)
        self.assertEqual(self.read().data["summary"]["all"],1)
        self.api.force_authenticate(user=self.site_manager)
        self.assertEqual(self.read().status_code,403)
        self.api.force_authenticate(user=self.other_company)
        self.assertEqual(self.read().data["summary"]["all"],0)
        self.api.force_authenticate(user=self.officer_user)
        self.assertEqual(self.read().status_code,403)
        self.api.force_authenticate(user=self.manager)
        AccessGrant.objects.filter(user=self.manager).delete()
        self.assertEqual(self.read().status_code,403)

    def test_invalid_filters_and_post_fail_closed(self):
        for q in ("window=all","status=no_show","limit=0","limit=101",
                  "limit=-1","offset=-1","offset=10001","offset=1e3",
                  "branch=notanid","organisation=%EF%BC%91"):
            response=self.read("?"+q)
            self.assertEqual(response.status_code,400,q)
        self.assertEqual(self.api.post("/api/v1/attendance/coverage/",{},format="json").status_code,405)

    def test_shift_ending_in_future_not_a_false_exception(self):
        self.duty(0.01,duration_hours=1)
        result=self.read()
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.data["total"],0)

    def test_quality_metrics_distinguish_recorded_from_verified_presence(self):
        self.duty(2)
        self.duty(3, attendance="absent")
        self.duty(4, attendance="present", check_in=True, check_out=True)
        self.duty(5, attendance="late", check_in=True)
        self.duty(0.01, duration_hours=3)
        result = self.read("?status=unconfirmed_check_in")
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["quality"], {
            "scheduled_duties": 4, "recorded_check_in": 2, "recorded_complete": 1,
            "recorded_absent": 1, "recorded_completeness_pct": 25.0,
            "independently_verified_presence": None, "verification_status": "not_measured",
        })
        self.assertEqual(result.data["branch_quality_total"], 1)
        self.assertEqual(result.data["branch_quality"][0]["shift__branch_id"], self.branch.pk)
        self.assertEqual(result["Cache-Control"], "private, no-store")
        self.api.force_authenticate(user=self.outsider)
        hidden = self.read()
        self.assertEqual(hidden.data["quality"]["scheduled_duties"], 0)
        self.assertIsNone(hidden.data["quality"]["recorded_completeness_pct"])
        self.assertEqual(hidden.data["branch_quality"], [])
        self.assertEqual(AuditEvent.objects.count(), 0)

    def test_thousand_ended_duties_exact_totals_and_bounded_page(self):
        from django.test.utils import CaptureQueriesContext
        from django.db import connection
        starts=self.now-timedelta(days=4)
        shifts=Shift.objects.bulk_create([Shift(organisation=self.org,branch=self.branch,site=self.site,
            starts_at=starts+timedelta(minutes=n),ends_at=starts+timedelta(minutes=n+1))
            for n in range(1000)],batch_size=200)
        ShiftAssignment.objects.bulk_create([ShiftAssignment(shift=s,employee=self.employee) for s in shifts],batch_size=200)
        with CaptureQueriesContext(connection) as captured:
            first=self.read("?limit=25")
        self.assertEqual(first.status_code,200,first.data)
        self.assertEqual(first.data["total"],1000)
        self.assertEqual(len(first.data["results"]),25)
        self.assertEqual(first.data["quality"]["scheduled_duties"],1000)
        self.assertLess(len(captured),30,"Coverage queries should not scale with page rows.")
        second=self.read("?limit=25&offset=25")
        self.assertFalse({x["assignment_id"] for x in first.data["results"]}&{x["assignment_id"] for x in second.data["results"]})
        self.api.force_authenticate(user=self.outsider)
        self.assertEqual(self.read().data["total"],0)
