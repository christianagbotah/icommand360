from datetime import date, timedelta
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient
from operations import models


class BranchOperationsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        U = get_user_model()
        cls.org = models.Organisation.objects.create(name="Regional Protective Services",slug="regional-protect")
        cls.other_org = models.Organisation.objects.create(name="Unrelated Firm",slug="unrelated-firm")
        cls.hq = models.Branch.objects.get(organisation=cls.org, is_head_office=True)
        cls.other_hq = models.Branch.objects.get(organisation=cls.other_org, is_head_office=True)
        cls.accra = models.Region.objects.create(organisation=cls.org,code="GA",name="Greater Accra")
        cls.ashanti = models.Region.objects.create(organisation=cls.org,code="AS",name="Ashanti")
        cls.kumasi = models.Branch.objects.create(organisation=cls.org,code="KSI",name="Kumasi Branch",region=cls.ashanti)
        cls.tema = models.Branch.objects.create(organisation=cls.org,code="TMA",name="Tema Branch",region=cls.accra)
        cls.ceo = U.objects.create_user("head-ceo",password="ExampleTestingPass!246")
        cls.kumasi_admin = U.objects.create_user("kumasi-admin",password="ExampleTestingPass!246")
        cls.tema_admin = U.objects.create_user("tema-admin",password="ExampleTestingPass!246")
        cls.regional_mgr = U.objects.create_user("regional-only",password="ExampleTestingPass!246")
        cls.stranger = U.objects.create_user("outsider",password="ExampleTestingPass!246")
        models.AccessGrant.objects.create(organisation=cls.org,user=cls.ceo,role="executive")
        models.AccessGrant.objects.create(organisation=cls.org,branch=cls.kumasi,user=cls.kumasi_admin,role="admin")
        models.AccessGrant.objects.create(organisation=cls.org,branch=cls.tema,user=cls.tema_admin,role="admin")
        models.AccessGrant.objects.create(organisation=cls.org,region=cls.ashanti,user=cls.regional_mgr,role="operations")
        cls.client_k = models.Client.objects.create(organisation=cls.org,branch=cls.kumasi,name="Mine Client",status="active")
        cls.client_t = models.Client.objects.create(organisation=cls.org,branch=cls.tema,name="Mall Client",status="active")
        cls.site_k = models.Site.objects.create(organisation=cls.org,branch=cls.kumasi,client=cls.client_k,region=cls.ashanti,
            code="MINE-01",name="Mine West",status="active")
        cls.site_t = models.Site.objects.create(organisation=cls.org,branch=cls.tema,client=cls.client_t,region=cls.accra,
            code="MALL-01",name="Mall Entrance",status="active")
        cls.supervisor_k = models.Employee.objects.create(organisation=cls.org,branch=cls.kumasi,region=cls.ashanti,
            employee_number="SUP-K",first_name="Ama",last_name="Owusu",role="supervisor",status="active")
        cls.guard_k = models.Employee.objects.create(organisation=cls.org,branch=cls.kumasi,region=cls.ashanti,
            employee_number="GRD-K",first_name="Kojo",last_name="Kwame",role="guard",status="active",supervisor=cls.supervisor_k)
        cls.supervisor_t = models.Employee.objects.create(organisation=cls.org,branch=cls.tema,region=cls.accra,
            employee_number="SUP-T",first_name="Dede",last_name="Aboagye",role="supervisor",status="active")
        cls.deployment = models.Deployment.objects.create(organisation=cls.org,branch=cls.kumasi,site=cls.site_k,
            employee=cls.guard_k,supervisor=cls.supervisor_k,starts_on=date(2026,1,1),status="active")
        cls.contract_k = models.Contract.objects.create(organisation=cls.org,branch=cls.kumasi,client=cls.client_k,
            contract_number="KSI-001",title="Mine protection",starts_on=date(2026,1,1),ends_on=date(2027,1,1),
            monthly_value=Decimal("12000"),status="active")
        cls.invoice_k = models.Invoice.objects.create(organisation=cls.org,branch=cls.kumasi,client=cls.client_k,
            number="K-INV",issued_on=date(2026,11,1),due_on=date(2026,11,30),subtotal=Decimal("1000"),
            tax=Decimal("0"),total=Decimal("1000"),status="part_paid")
        models.Payment.objects.create(organisation=cls.org,branch=cls.kumasi,invoice=cls.invoice_k,
            reference="K-PAID",received_on=date(2026,11,4),amount=Decimal("350"))
        cls.invoice_t = models.Invoice.objects.create(organisation=cls.org,branch=cls.tema,client=cls.client_t,
            number="T-INV",issued_on=date(2026,11,1),due_on=date(2026,11,30),
            subtotal=Decimal("5000"),tax=Decimal("0"),total=Decimal("5000"),status="issued")

    def setUp(self):
        self.api = APIClient()

    def become(self,user):
        self.api.force_authenticate(user=user)

    def test_auto_head_office_creation_and_only_one_hq(self):
        self.assertTrue(self.hq.is_head_office)
        self.assertEqual(models.Branch.objects.filter(organisation=self.org,is_head_office=True).count(),1)
        response=self.api.get("/api/v1/branches/")
        self.assertEqual(response.status_code,403) # anonymous authentication required

    def test_ceo_sees_consolidated_and_one_branch(self):
        self.become(self.ceo)
        response=self.api.get(f"/api/v1/overview/?organisation_id={self.org.id}")
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.data["scope"],"head_office_consolidated")
        self.assertEqual(response.data["metrics"]["active_staff"],3)
        self.assertEqual(response.data["metrics"]["outstanding_receivables"],"5650.00")
        self.assertEqual(len(response.data["branches"]),3)
        one=self.api.get(f"/api/v1/overview/?organisation_id={self.org.id}&branch_id={self.kumasi.id}")
        self.assertEqual(one.status_code,200)
        self.assertEqual(one.data["metrics"]["active_staff"],2)
        self.assertEqual(one.data["metrics"]["outstanding_receivables"],"650.00")
        self.assertEqual(one.data["scope"],"branch")

    def test_branch_manager_only_sees_own_data(self):
        self.become(self.kumasi_admin)
        clients=self.api.get("/api/v1/clients/")
        self.assertEqual(clients.status_code,200)
        self.assertEqual(clients.data["count"],1)
        self.assertEqual(clients.data["results"][0]["name"],"Mine Client")
        self.assertEqual(self.api.get(f"/api/v1/clients/{self.client_t.id}/").status_code,404)
        self.assertEqual(self.api.get(f"/api/v1/branches/{self.tema.id}/").status_code,404)
        summary=self.api.get(f"/api/v1/overview/?organisation_id={self.org.id}")
        self.assertEqual(summary.status_code,200)
        self.assertEqual(summary.data["branch_id"],self.kumasi.id)
        self.assertEqual(summary.data["metrics"]["active_staff"],2)
        self.assertEqual(summary.data["metrics"]["outstanding_receivables"],"650.00")
        self.assertEqual([x["id"] for x in summary.data["branches"]],[self.kumasi.id])
        forbidden=self.api.get(f"/api/v1/overview/?organisation_id={self.org.id}&branch_id={self.tema.id}")
        self.assertEqual(forbidden.status_code,403)
        self.assertEqual(self.api.get("/api/v1/invoices/").data["count"],1)
        self.assertEqual(self.api.get("/api/v1/contracts/").data["count"],1)
        self.assertEqual(self.api.get("/api/v1/region-supervision/?region_id="+str(self.accra.id)).data["supervisor_count"],0)

    def test_invoice_grid_rejects_mismatched_client_and_never_discloses_foreign_receipt(self):
        self.become(self.kumasi_admin)
        foreign=models.Invoice.objects.create(organisation=self.org,branch=self.kumasi,client=self.client_t,
            number="CORRUPT-SYNTHETIC-SCOPE",issued_on=date(2026,11,1),due_on=date(2026,11,30),
            subtotal=Decimal("100"),total=Decimal("100"),status="issued")
        models.Payment.objects.create(organisation=self.other_org,branch=self.other_hq,invoice=self.invoice_k,
            reference="PRIVATE-SYNTHETIC-RECEIPT",received_on=date(2026,11,4),amount=Decimal("25"))
        self.assertEqual(self.api.get(f"/api/v1/invoices/{foreign.pk}/").status_code,404)
        result=self.api.get(f"/api/v1/invoices/{self.invoice_k.pk}/")
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(result.data["payments"],[])
        self.assertTrue(result.data["payment_reconciliation_required"])
        self.assertNotIn("PRIVATE-SYNTHETIC-RECEIPT",str(result.data))
        self.assertEqual(result["Cache-Control"],"private, no-store")
        self.assertEqual(self.api.get("/api/v1/invoices/").data["count"],1)

    def test_financial_dashboard_withholds_inconsistent_or_mixed_currency_totals(self):
        self.become(self.kumasi_admin)
        account=f"/api/v1/client-account/?client_id={self.client_k.pk}"
        overview=f"/api/v1/overview/?organisation_id={self.org.pk}"
        before=self.api.get(account)
        self.assertEqual(before.status_code,200,before.data)
        self.assertEqual(before.data["outstanding"],"650.00")
        self.assertEqual(before.data["reconciliation_required"],0)
        for values in ({"currency":"USD"},{"status":"paid"},{"total":Decimal("999.00")}):
            with self.subTest(values=values):
                models.Invoice.objects.filter(pk=self.invoice_k.pk).update(currency="GHS",status="part_paid",total=Decimal("1000.00"))
                models.Invoice.objects.filter(pk=self.invoice_k.pk).update(**values)
                result=self.api.get(account)
                self.assertEqual(result.status_code,200,result.data)
                self.assertIsNone(result.data["outstanding"])
                self.assertIsNone(result.data["payments_recorded"])
                self.assertEqual(result.data["reconciliation_required"],1)
                metrics=self.api.get(overview).data["metrics"]
                self.assertIsNone(metrics["outstanding_receivables"])
                self.assertEqual(metrics["receivables_reconciliation_required"],1)
        self.become(self.tema_admin)
        metrics=self.api.get(overview).data["metrics"]
        self.assertEqual(metrics["outstanding_receivables"],"5000.00")
        self.assertEqual(metrics["receivables_reconciliation_required"],0)

    def test_receivable_summary_uses_one_snapshot_and_counts_every_receipt(self):
        from operations.receivable_reminder_views import recorded_summary
        models.Payment.objects.create(organisation=self.org,branch=self.kumasi,invoice=self.invoice_k,
            reference="SECOND-RECEIPT",received_on=date(2026,11,5),amount=Decimal("50"))
        bills=models.Invoice.objects.filter(organisation=self.org,status__in=("issued","part_paid","paid"))
        with self.assertNumQueries(1):
            result=recorded_summary(bills)
        self.assertEqual(result,{"invoiced":"6000.00","recorded":"400.00","outstanding":"5600.00",
            "reconciliation_required":0})
        # A malformed extra invoice cannot disappear from the raw population.
        models.Invoice.objects.create(organisation=self.org,branch=self.kumasi,client=self.client_t,
            number="BAD-SUMMARY-SCOPE",issued_on=date(2026,11,1),due_on=date(2026,11,30),
            subtotal=Decimal("100"),total=Decimal("100"),status="issued")
        with self.assertNumQueries(1):
            result=recorded_summary(bills)
        self.assertEqual(result,{"invoiced":None,"recorded":None,"outstanding":None,
            "reconciliation_required":1})

    def test_branch_manager_can_add_local_client_and_cannot_add_other_branch(self):
        self.become(self.kumasi_admin)
        own=self.api.post("/api/v1/clients/",{
            "organisation":self.org.id,"name":"New Mine Client","status":"active"},format="json")
        self.assertEqual(own.status_code,201,own.data)
        self.assertEqual(own.data["branch"],self.kumasi.id)
        foreign=self.api.post("/api/v1/clients/",{
            "organisation":self.org.id,"branch":self.tema.id,"name":"Foreign Client","status":"active"},format="json")
        self.assertEqual(foreign.status_code,403)
        self.assertFalse(models.Client.objects.filter(name="Foreign Client").exists())
        update=self.api.patch(f"/api/v1/clients/{self.client_k.id}/",{"branch":self.tema.id},format="json")
        self.assertEqual(update.status_code,403)
        self.assertEqual(models.Client.objects.get(pk=self.client_k.id).branch_id,self.kumasi.id)

    def test_branch_mgr_cannot_create_branch_or_edit_hq_branding(self):
        self.become(self.kumasi_admin)
        attempt=self.api.post("/api/v1/branches/",{
            "organisation":self.org.id,"name":"Tamale","code":"TAM"},format="json")
        self.assertEqual(attempt.status_code,403)
        branding=self.api.patch(f"/api/v1/branding/?organisation_id={self.org.pk}",{
            "display_name":"Hacked brand"},format="json")
        self.assertEqual(branding.status_code,403)

    def test_head_office_creates_branch_and_rejects_other_org_region(self):
        self.become(self.ceo)
        response=self.api.post("/api/v1/branches/",{
            "organisation":self.org.id,"code":"CAP","name":"Cape Coast Branch","region":self.accra.id,
            "address":"Somewhere in Central region","status":"active"},format="json")
        self.assertEqual(response.status_code,201,response.data)
        self.assertFalse(response.data["is_head_office"])
        other_region=models.Region.objects.create(organisation=self.other_org,code="WR",name="Western")
        wrong=self.api.post("/api/v1/branches/",{
            "organisation":self.org.id,"name":"Invalid","code":"BAD","region":other_region.id},format="json")
        self.assertEqual(wrong.status_code,400)
        self.assertFalse(models.Branch.objects.filter(code="BAD").exists())

    def test_cross_branch_site_and_contract_validation(self):
        self.become(self.kumasi_admin)
        bad_site=self.api.post("/api/v1/sites/",{
            "organisation":self.org.id,"branch":self.kumasi.id,
            "client":self.client_t.id,"region":self.ashanti.id,"code":"WRONG","name":"Bad Link"},format="json")
        self.assertEqual(bad_site.status_code,400)
        self.assertFalse(models.Site.objects.filter(code="WRONG").exists())
        bad_contract=self.api.post("/api/v1/contracts/",{
            "organisation":self.org.id,"branch":self.kumasi.id,"client":self.client_t.id,
            "contract_number":"BAD-001","title":"Wrong","starts_on":"2026-11-01",
            "ends_on":"2027-11-01"},format="json")
        # Branch admin may write contracts, but a different branch's client cannot be linked.
        self.assertEqual(bad_contract.status_code,400)
        self.assertFalse(models.Contract.objects.filter(contract_number="BAD-001").exists())

    def test_cross_branch_deployment_shift_and_payroll_validation(self):
        self.become(self.kumasi_admin)
        wrong=self.api.post("/api/v1/deployments/",{
            "organisation":self.org.id,"branch":self.kumasi.id,
            "site":self.site_t.id,"employee":self.guard_k.id,
            "starts_on":"2026-11-20"},format="json")
        self.assertEqual(wrong.status_code,400)
        shift=models.Shift(organisation=self.org,branch=self.kumasi,site=self.site_t,
            starts_at="2026-11-21T08:00:00+00:00",ends_at="2026-11-21T16:00:00+00:00")
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError):shift.full_clean()
        payroll=models.PayrollRun.objects.create(organisation=self.org,branch=self.kumasi,period_month=date(2026,11,1))
        slip=models.Payslip(payroll_run=payroll,employee=self.supervisor_t,net_pay=Decimal("0"))
        with self.assertRaises(ValidationError):slip.full_clean()

    def test_region_only_grant_not_upgraded_to_branch(self):
        self.become(self.regional_mgr)
        self.assertEqual(self.api.get("/api/v1/clients/").data["count"],0)
        self.assertEqual(self.api.get(f"/api/v1/overview/?organisation_id={self.org.id}").status_code,403)

    def test_other_organisation_never_leaks(self):
        self.become(self.kumasi_admin)
        wrong=self.api.get(f"/api/v1/overview/?organisation_id={self.other_org.id}")
        self.assertEqual(wrong.status_code,403)
        self.assertEqual(self.api.get("/api/v1/branches/?organisation="+str(self.other_org.pk)).data["count"],0)

    def test_hq_manages_region_and_branch_cannot(self):
        self.become(self.ceo)
        created=self.api.post('/api/v1/regions/',{'organisation':self.org.id,'code':'CR','name':'Central'},format='json')
        self.assertEqual(created.status_code,201,created.data)
        self.become(self.kumasi_admin)
        rejected=self.api.post('/api/v1/regions/',{'organisation':self.org.id,'code':'OT','name':'Oti'},format='json')
        self.assertEqual(rejected.status_code,403)
        self.assertFalse(models.Region.objects.filter(code='OT',organisation=self.org).exists())

    def test_branches_cannot_be_deleted(self):
        self.become(self.ceo)
        self.assertEqual(self.api.delete(f'/api/v1/branches/{self.hq.id}/').status_code,405)
        self.assertEqual(self.api.delete(f'/api/v1/branches/{self.kumasi.id}/').status_code,405)

    def test_duplicate_corporate_or_branch_grants_are_rejected(self):
        from django.db import IntegrityError, transaction
        with self.assertRaises(IntegrityError), transaction.atomic():
            models.AccessGrant.objects.create(organisation=self.org,user=self.ceo,role='executive')
        with self.assertRaises(IntegrityError), transaction.atomic():
            models.AccessGrant.objects.create(organisation=self.org,branch=self.kumasi,user=self.kumasi_admin,role='admin')

    def test_branch_staff_cannot_use_global_django_admin(self):
        self.kumasi_admin.is_staff = True
        self.kumasi_admin.save(update_fields=['is_staff'])
        self.api.force_login(self.kumasi_admin)
        response = self.api.get('/admin/')
        self.assertNotEqual(response.status_code,200)
