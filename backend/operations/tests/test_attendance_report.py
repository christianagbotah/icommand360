"""Branch/Site attendance coverage reporting: complete, read-only and tenant safe."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from operations.models import (
    AccessGrant, AuditEvent, Branch, Client, Employee, Organisation,
    Region, Shift, ShiftAssignment, Site,
)

STATUSES = (
    "completed", "checked_in", "awaiting_check_in", "ended_unconfirmed",
    "overdue_check_out", "recorded_absent", "requires_review",
)


class AttendanceReportTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.org = Organisation.objects.create(name="Alpha Coverage", slug="alpha-coverage")
        self.foreign = Organisation.objects.create(name="Beta Coverage", slug="beta-coverage")
        self.branch = Branch.objects.create(organisation=self.org, name="Accra", code="ACC")
        self.sibling_branch = Branch.objects.create(
            organisation=self.org, name="Takoradi", code="TAK")
        self.foreign_branch = Branch.objects.create(
            organisation=self.foreign, name="Other", code="OTH")
        self.region = Region.objects.create(
            organisation=self.org, name="Greater Accra", code="GA")
        self.foreign_region = Region.objects.create(
            organisation=self.foreign, name="Other Region", code="OR")
        self.client = Client.objects.create(
            organisation=self.org, branch=self.branch, name="Anchor Client")
        self.sibling_client = Client.objects.create(
            organisation=self.org, branch=self.sibling_branch, name="Sibling Client")
        self.foreign_client = Client.objects.create(
            organisation=self.foreign, branch=self.foreign_branch, name="Foreign Client")
        self.site = Site.objects.create(
            organisation=self.org, branch=self.branch, client=self.client,
            region=self.region, code="ACC1", name="Front Gate")
        self.second_site = Site.objects.create(
            organisation=self.org, branch=self.branch, client=self.client,
            region=self.region, code="ACC2", name="Loading Bay")
        self.sibling_site = Site.objects.create(
            organisation=self.org, branch=self.sibling_branch, client=self.sibling_client,
            region=self.region, code="TAK1", name="Takoradi Post")
        self.foreign_site = Site.objects.create(
            organisation=self.foreign, branch=self.foreign_branch, client=self.foreign_client,
            region=self.foreign_region, code="OTH1", name="Other Post")
        self.staff = Employee.objects.create(
            organisation=self.org, branch=self.branch, employee_number="A-1",
            first_name="Alpha", last_name="Officer", role="guard")
        self.sibling_staff = Employee.objects.create(
            organisation=self.org, branch=self.sibling_branch, employee_number="A-2",
            first_name="Sibling", last_name="Officer", role="guard")
        self.foreign_staff = Employee.objects.create(
            organisation=self.foreign, branch=self.foreign_branch, employee_number="B-1",
            first_name="Foreign", last_name="Officer", role="guard")
        self.manager = User.objects.create_user("cov-report-manager")
        self.hq = User.objects.create_user("cov-report-hq")
        self.other_manager = User.objects.create_user("cov-report-other")
        self.site_manager = User.objects.create_user("cov-report-site")
        self.guard = User.objects.create_user("cov-report-guard")
        self.foreign_manager = User.objects.create_user("cov-report-foreign")
        AccessGrant.objects.create(
            organisation=self.org, branch=self.branch, user=self.manager, role="supervisor")
        AccessGrant.objects.create(
            organisation=self.org, user=self.hq, role="operations")
        AccessGrant.objects.create(
            organisation=self.org, branch=self.sibling_branch,
            user=self.other_manager, role="supervisor")
        AccessGrant.objects.create(
            organisation=self.org, site=self.site, user=self.site_manager, role="supervisor")
        AccessGrant.objects.create(
            organisation=self.org, branch=self.branch, user=self.guard, role="guard")
        AccessGrant.objects.create(
            organisation=self.foreign, user=self.foreign_manager, role="executive")
        self.now = timezone.now()
        self.api = APIClient()
        self.api.force_authenticate(user=self.manager)

    def duty(self, *, hours_before, duration=2, attendance="scheduled",
             recorded_in=False, recorded_out=False, site=None, staff=None):
        site = site or self.site
        staff = staff or self.staff
        start = self.now - timedelta(hours=hours_before)
        shift = Shift.objects.create(
            organisation=site.organisation, branch=site.branch, site=site,
            starts_at=start, ends_at=start+timedelta(hours=duration))
        return ShiftAssignment.objects.create(
            shift=shift, employee=staff, attendance=attendance,
            check_in=(start+timedelta(minutes=5)) if recorded_in else None,
            check_out=(start+timedelta(hours=duration-1)) if recorded_out else None,
        )

    def read(self, suffix=""):
        return self.api.get("/api/v1/attendance/report/"+suffix)

    def seed_all_categories(self):
        self.duty(hours_before=96, attendance="present",
                  recorded_in=True, recorded_out=True)
        self.duty(hours_before=2, duration=4, attendance="present", recorded_in=True)
        self.duty(hours_before=1, duration=4)
        self.duty(hours_before=27)
        self.duty(hours_before=30, attendance="late", recorded_in=True)
        self.duty(hours_before=50, attendance="absent")
        self.duty(hours_before=53, attendance="present")

    def test_each_duty_in_exactly_one_classification_and_no_mutation(self):
        self.seed_all_categories()
        response = self.read()
        self.assertEqual(response.status_code, 200, response.data)
        summary = response.data["summary"]
        self.assertEqual(summary["total"], 7)
        for category in STATUSES:
            self.assertEqual(summary[category], 1, category)
        self.assertEqual(sum(summary[cat] for cat in STATUSES), summary["total"])
        self.assertEqual(summary["needs_followup"], 3)
        self.assertEqual(response.data["branches_total"], 1)
        self.assertEqual(response.data["branches"][0]["total"], 7)
        self.assertEqual(response.data["sites_total"], 1)
        self.assertEqual(response.data["sites"][0]["needs_followup"], 3)
        self.assertEqual(AuditEvent.objects.count(), 0)
        self.assertEqual(ShiftAssignment.objects.count(), 7)
        self.assertIn("not verified physical presence", response.data["notice"])

    def test_site_grouping_pagination_and_scope_filters(self):
        self.duty(hours_before=20)
        self.duty(hours_before=45, site=self.second_site,
                  attendance="present", recorded_in=True, recorded_out=True)
        self.duty(hours_before=70, site=self.sibling_site, staff=self.sibling_staff)
        self.duty(hours_before=78, site=self.foreign_site, staff=self.foreign_staff)
        result = self.read("?site_limit=1")
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["summary"]["total"], 2)
        self.assertEqual(result.data["sites_total"], 2)
        self.assertEqual(len(result.data["sites"]), 1)
        self.assertTrue(result.data["site_has_more"])
        second = self.read("?site_limit=1&site_offset=1")
        self.assertEqual(len(second.data["sites"]), 1)
        self.assertFalse(second.data["site_has_more"])
        self.assertNotEqual(result.data["sites"][0]["site"], second.data["sites"][0]["site"])
        self.api.force_authenticate(user=self.hq)
        self.assertEqual(self.read().data["summary"]["total"], 3)
        self.assertEqual(self.read("?branch=%s"%self.branch.pk).data["summary"]["total"],2)
        self.assertEqual(self.read("?site=%s"%self.site.pk).data["summary"]["total"],1)
        self.api.force_authenticate(user=self.manager)
        self.assertEqual(self.read("?site=%s"%self.sibling_site.pk).data["summary"]["total"],0)
        self.assertEqual(self.read("?organisation=%s"%self.foreign.pk).data["summary"]["total"],0)

    def test_period_and_not_yet_started_shifts(self):
        self.duty(hours_before=150)
        self.duty(hours_before=220)
        self.duty(hours_before=-1)
        response = self.read()
        self.assertEqual(response.data["summary"]["total"],1)
        self.assertEqual(self.read("?window=30d").data["summary"]["total"],2)

    def test_permissions_revocation_and_separate_tenants(self):
        self.duty(hours_before=20)
        for user, expected in (
            (self.hq,1),(self.other_manager,0),(self.foreign_manager,0),
        ):
            self.api.force_authenticate(user=user)
            res = self.read()
            self.assertEqual(res.status_code,200,res.data)
            self.assertEqual(res.data["summary"]["total"],expected)
        for user in (self.site_manager,self.guard):
            self.api.force_authenticate(user=user)
            self.assertEqual(self.read().status_code,403)
        self.api.force_authenticate(user=self.manager)
        AccessGrant.objects.filter(user=self.manager).delete()
        self.assertEqual(self.read().status_code,403)
        self.api.force_authenticate(user=None)
        self.assertIn(self.read().status_code,(401,403))
        self.api.force_authenticate(user=self.hq)
        self.hq.is_active=False
        self.hq.save(update_fields=["is_active"])
        self.assertEqual(self.read().status_code,403)

    def test_invalid_filters_and_no_write_method(self):
        for q in (
            "window=today","window=all","site_limit=0","site_limit=51",
            "site_offset=-1","site_offset=10001","site=bad",
            "branch=0","organisation=%EF%BC%91","site=999999999999999999999999",
        ):
            self.assertEqual(self.read("?"+q).status_code,400,q)
        response=self.api.post("/api/v1/attendance/report/",{},format="json")
        self.assertEqual(response.status_code,405)
