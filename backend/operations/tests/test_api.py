from datetime import date, timedelta
from decimal import Decimal
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient
from operations import models


class EnterpriseAccessTests(TestCase):
    def setUp(self):
        self.a = models.Organisation.objects.create(name="Example Security A", slug="example-a")
        self.b = models.Organisation.objects.create(name="Example Security B", slug="example-b")
        self.exec = User.objects.create_user("ceo", password="Strong!DemoPass239")
        self.field = User.objects.create_user("officer", password="Strong!DemoPass239")
        self.noaccess = User.objects.create_user("stranger", password="Strong!DemoPass239")
        models.AccessGrant.objects.create(user=self.exec, organisation=self.a, role="executive")
        models.AccessGrant.objects.create(user=self.field, organisation=self.a, role="guard")
        self.region_a = models.Region.objects.create(organisation=self.a, code="GA", name="Greater Accra")
        self.region_b = models.Region.objects.create(organisation=self.b, code="AS", name="Ashanti")
        self.client_a = models.Client.objects.create(organisation=self.a, name="Example Client A", status="active")
        self.client_b = models.Client.objects.create(organisation=self.b, name="Example Client B", status="active")
        self.site = models.Site.objects.create(organisation=self.a, client=self.client_a, region=self.region_a, code="EA-1", name="Test Facility")
        self.employee = models.Employee.objects.create(organisation=self.a, user=self.field, employee_number="EA-001",
            first_name="Ada", last_name="Mensah", role="guard")
        self.api = APIClient()

    def test_ceo_scope_excludes_other_organisation(self):
        self.api.force_authenticate(user=self.exec)
        result = self.api.get("/api/v1/clients/")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.data["count"], 1)
        self.assertEqual(result.data["results"][0]["name"], "Example Client A")
        self.assertEqual(self.api.get(f"/api/v1/clients/{self.client_b.pk}/").status_code, 404)

    def test_guard_can_see_own_organisation_for_theme_but_not_other(self):
        self.api.force_authenticate(user=self.field)
        result = self.api.get("/api/v1/organisations/")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.data["count"], 1)
        self.assertEqual(result.data["results"][0]["name"], "Example Security A")
        self.assertEqual(self.api.get(f"/api/v1/organisations/{self.b.pk}/").status_code, 404)

    def test_guard_cannot_view_management_or_create_client(self):
        self.api.force_authenticate(user=self.field)
        self.assertEqual(self.api.get("/api/v1/overview/").status_code, 403)
        self.assertEqual(self.api.get("/api/v1/clients/").data["count"], 0)
        self.assertEqual(self.api.post("/api/v1/clients/", {"organisation": self.a.pk, "name": "Unauthorized"}).status_code, 403)

    def test_cross_organisation_relation_is_rejected(self):
        self.api.force_authenticate(user=self.exec)
        result = self.api.post("/api/v1/sites/", {"organisation": self.a.pk, "client": self.client_b.pk,
            "region": self.region_a.pk, "code": "ERR", "name": "Bad Scope"})
        self.assertEqual(result.status_code, 400)
        self.assertFalse(models.Site.objects.filter(code="ERR").exists())

    def test_no_access_user_sees_no_records(self):
        self.api.force_authenticate(user=self.noaccess)
        self.assertEqual(self.api.get("/api/v1/clients/").data["count"], 0)
        self.assertEqual(self.api.get("/api/v1/overview/").status_code, 403)

    def test_own_shifts_do_not_show_others(self):
        other = models.Employee.objects.create(organisation=self.a, employee_number="EA-002", first_name="Kojo", last_name="Owusu")
        from django.utils import timezone
        starts = timezone.now() + timedelta(hours=3)
        shift = models.Shift.objects.create(organisation=self.a, site=self.site, starts_at=starts, ends_at=starts + timedelta(hours=8))
        models.ShiftAssignment.objects.create(shift=shift, employee=other)
        self.api.force_authenticate(user=self.field)
        self.assertEqual(len(self.api.get("/api/v1/my-shifts/").data), 0)
        models.ShiftAssignment.objects.create(shift=shift, employee=self.employee)
        self.assertEqual(len(self.api.get("/api/v1/my-shifts/").data), 1)

    def test_only_paid_payslips_are_visible_to_self(self):
        run = models.PayrollRun.objects.create(organisation=self.a, period_month=date(2026, 11, 1), status="draft")
        slip = models.Payslip.objects.create(payroll_run=run, employee=self.employee,
            basic=Decimal("1000"), allowances=Decimal("100"), deductions=Decimal("50"), net_pay=Decimal("1050"))
        self.api.force_authenticate(user=self.field)
        self.assertEqual(len(self.api.get("/api/v1/my-payslips/").data), 0)
        run.status = "paid"; run.save()
        self.assertEqual(len(self.api.get("/api/v1/my-payslips/").data), 1)

    def test_dashboard_truthfully_reports_empty_finance(self):
        self.api.force_authenticate(user=self.exec)
        result = self.api.get("/api/v1/overview/")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.data["metrics"]["active_staff"], 1)
        self.assertEqual(result.data["metrics"]["outstanding_receivables"], "0.00")
        self.assertEqual(result.data["metrics"]["receivables_reconciliation_required"], 0)

    def test_region_scoped_finance_grant_cannot_read_org_wide_finance(self):
        finance = User.objects.create_user("regional-finance", password="Strong!DemoPass239")
        models.AccessGrant.objects.create(user=finance, organisation=self.a, region=self.region_a, role="finance")
        self.api.force_authenticate(user=finance)
        self.assertEqual(self.api.get("/api/v1/invoices/").data["count"], 0)
        self.assertEqual(self.api.get("/api/v1/overview/").status_code, 403)


    def test_region_supervision_and_scope(self):
        supervisor = models.Employee.objects.create(organisation=self.a, employee_number="EA-SUP1",
            first_name="Dela", last_name="Amartey", role="supervisor", region=self.region_a)
        self.employee.supervisor = supervisor
        self.employee.region = self.region_a
        self.employee.save()
        self.api.force_authenticate(user=self.exec)
        result = self.api.get(f"/api/v1/region-supervision/?region_id={self.region_a.id}")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.data["supervisor_count"], 1)
        self.assertEqual(result.data["supervisors"][0]["active_team_size"], 1)
        forbidden = self.api.get(f"/api/v1/region-supervision/?region_id={self.region_b.id}")
        self.assertEqual(forbidden.status_code, 403)

    def test_client_account_summary_and_access(self):
        hq = models.Branch.objects.get(organisation=self.a, is_head_office=True)
        self.client_a.branch = hq
        self.client_a.save(update_fields=["branch"])
        models.Invoice.objects.create(organisation=self.a, branch=hq, client=self.client_a, number="INV-A-01",
            issued_on=date(2026,11,1), due_on=date(2026,11,30), subtotal=Decimal("1000"),
            tax=Decimal("0"), total=Decimal("1000"), status="part_paid")
        inv = models.Invoice.objects.get(number="INV-A-01")
        models.Payment.objects.create(organisation=self.a, branch=hq, invoice=inv, reference="P-01",
            received_on=date(2026,11,4), amount=Decimal("300"))
        self.api.force_authenticate(user=self.exec)
        result = self.api.get(f"/api/v1/client-account/?client_id={self.client_a.id}")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.data["outstanding"], "700.00")
        self.assertEqual(result.data["payments_recorded"], "300.00")
        self.assertEqual(result.data["reconciliation_required"], 0)
        # Missing branch metadata is not permission to expose a legacy account.
        models.Client.objects.filter(pk=self.client_a.pk).update(branch=None)
        self.assertEqual(self.api.get(f"/api/v1/client-account/?client_id={self.client_a.id}").status_code, 403)
        models.Client.objects.filter(pk=self.client_a.pk).update(branch=hq)
        self.assertEqual(self.api.get(f"/api/v1/client-account/?client_id={self.client_b.id}").status_code, 403)
        self.api.force_authenticate(user=self.field)
        self.assertEqual(self.api.get(f"/api/v1/client-account/?client_id={self.client_a.id}").status_code, 403)
