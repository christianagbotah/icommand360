"""Tenant boundaries, dual-control approvals, overspend limits and existing-account access."""
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient
from operations import models


class FinanceAndAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org=models.Organisation.objects.create(name="Cedar Pilot",slug="cedar-pilot")
        cls.another=models.Organisation.objects.create(name="Different Tenant",slug="different-tenant")
        cls.branch=models.Branch.objects.create(organisation=cls.org,name="Accra",code="ACC")
        cls.branch_two=models.Branch.objects.create(organisation=cls.org,name="Tema",code="TMA")
        cls.foreign=models.Branch.objects.create(organisation=cls.another,name="Takoradi",code="TAK")
        User=get_user_model()
        cls.cfo=User.objects.create_user("cfo",password="ValidTesting#Password24")
        cls.ceo=User.objects.create_user("ceo",password="ValidTesting#Password24")
        cls.finance2=User.objects.create_user("finance2",password="ValidTesting#Password24")
        cls.branch_mgr=User.objects.create_user("branch-manager",password="ValidTesting#Password24")
        cls.branch_mgr2=User.objects.create_user("branch-manager-2",password="ValidTesting#Password24")
        cls.foreign_mgr=User.objects.create_user("foreign-manager",password="ValidTesting#Password24")
        cls.stranger=User.objects.create_user("not-in-company",password="ValidTesting#Password24")
        cls.new_guard=User.objects.create_user("local-guard",password="ValidTesting#Password24")
        cls.hq_employee=User.objects.create_user("hq-employee",password="ValidTesting#Password24")
        cls.superuser=User.objects.create_superuser("root-fake",password="ValidTesting#Password24")
        for user,org,branch,role in [
            (cls.cfo,cls.org,None,"finance"),(cls.ceo,cls.org,None,"executive"),
            (cls.finance2,cls.org,None,"admin"),(cls.branch_mgr,cls.org,cls.branch,"operations"),
            (cls.branch_mgr2,cls.org,cls.branch_two,"admin"),
            (cls.foreign_mgr,cls.another,cls.foreign,"admin"),
            (cls.new_guard,cls.org,cls.branch,"guard"),
            (cls.hq_employee,cls.org,None,"hr"),
        ]:
            models.AccessGrant.objects.create(user=user,organisation=org,branch=branch,role=role)
        cls.guard=models.Employee.objects.create(
            organisation=cls.org,branch=cls.branch,employee_number="CD001",first_name="Mimi",
            last_name="Agyei",role="guard",user=cls.new_guard,status="active",
        )
    def setUp(self):
        # Isolate DRF rate-limit cache across cases without disabling production throttling.
        cache.clear()
        self.api=APIClient()
    def as_user(self,user):
        self.api.force_authenticate(user=user)
    def create_budget(self,branch=None,amount="1000.00",category="transport",user=None,month="2026-11-01"):
        self.as_user(user or self.cfo)
        return self.api.post("/api/v1/branch-budgets/",{
            "organisation":self.org.pk,"branch":(branch or self.branch).pk,
            "category":category,"period_month":month,"ceiling":amount
        },format="json")
    def request_expense(self,budget_id,amount="400.00",user=None,reference="PO-NEW"):
        self.as_user(user or self.branch_mgr)
        return self.api.post("/api/v1/branch-expenses/",{
            "budget":budget_id,"amount":amount,"vendor":"Community Fuels Ltd",
            "purpose":"Petrol and transport for security patrols",
            "document_reference":reference,
        },format="json")
    def decision(self,record_id,decision,user=None,**kwargs):
        self.as_user(user or self.cfo)
        return self.api.post(f"/api/v1/branch-expenses/{record_id}/decision/",{
            "decision":decision,"decision_note":"Approved for operational need",**kwargs,
        },format="json")

    def test_budget_created_only_by_hq_finance_not_branch_management(self):
        blocked=self.create_budget(user=self.branch_mgr)
        self.assertEqual(blocked.status_code,403)
        created=self.create_budget()
        self.assertEqual(created.status_code,201,created.data)
        self.assertEqual(created.data["ceiling"],"1000.00")
        self.assertEqual(created.data["available"],"1000.00")

    def test_budget_period_is_first_day_and_duplicate_budget_rejected(self):
        invalid=self.create_budget(month="2026-11-20")
        self.assertEqual(invalid.status_code,400)
        created=self.create_budget()
        self.assertEqual(created.status_code,201)
        self.assertEqual(self.create_budget().status_code,400)

    def test_branch_scope_and_other_tenant_do_not_see_finances(self):
        one=self.create_budget()
        two=self.create_budget(branch=self.branch_two,category="uniforms")
        self.assertEqual(one.status_code,201)
        self.assertEqual(two.status_code,201)
        self.as_user(self.branch_mgr)
        response=self.api.get(f"/api/v1/branch-budgets/?organisation={self.org.pk}")
        self.assertEqual(response.status_code,200)
        self.assertEqual([r["id"] for r in response.data],[one.data["id"]])
        self.as_user(self.foreign_mgr)
        response=self.api.get(f"/api/v1/branch-budgets/?organisation={self.org.pk}")
        self.assertEqual(response.status_code,403)
        self.as_user(self.stranger)
        self.assertEqual(self.api.get(f"/api/v1/branch-budgets/?organisation={self.org.pk}").status_code,403)

    def test_new_expenses_pending_until_different_hq_approver(self):
        budget=self.create_budget().data
        req=self.request_expense(budget["id"])
        self.assertEqual(req.status_code,201,req.data)
        self.assertEqual(req.data["status"],"pending")
        self.as_user(self.branch_mgr)
        self.assertEqual(self.api.get(f"/api/v1/branch-expenses/?organisation={self.org.pk}").status_code,200)
        self.assertEqual(self.decision(req.data["id"],"approve",user=self.branch_mgr).status_code,403)
        approval=self.decision(req.data["id"],"approve",user=self.cfo)
        self.assertEqual(approval.status_code,200,approval.data)
        self.assertEqual(approval.data["status"],"approved")
        self.as_user(self.branch_mgr)
        updated=self.api.get(f"/api/v1/branch-budgets/?organisation={self.org.pk}")
        self.assertEqual(updated.data[0]["available"],"600.00")
        self.assertEqual(updated.data[0]["committed"],"400.00")

    def test_requester_with_hq_privileges_may_not_self_approve(self):
        budget=self.create_budget().data
        req=self.request_expense(budget["id"],user=self.cfo)
        self.assertEqual(req.status_code,201)
        self.assertEqual(self.decision(req.data["id"],"approve",user=self.cfo).status_code,403)
        self.assertEqual(self.decision(req.data["id"],"approve",user=self.ceo).status_code,200)

    def test_prevent_approval_over_budget_two_requests(self):
        budget=self.create_budget().data
        a=self.request_expense(budget["id"],amount="700.00",reference="A")
        b=self.request_expense(budget["id"],amount="600.00",reference="B")
        self.assertEqual(a.status_code,201)
        self.assertEqual(b.status_code,201)
        self.assertEqual(self.decision(a.data["id"],"approve").status_code,200)
        reject=self.decision(b.data["id"],"approve")
        self.assertEqual(reject.status_code,400,reject.data)
        self.assertIn("budget",str(reject.data).lower())
        self.assertEqual(models.ExpenseRequest.objects.get(pk=b.data["id"]).status,"pending")
        self.assertEqual(self.api.get(f"/api/v1/branch-budgets/?organisation={self.org.pk}").data[0]["available"],"300.00")

    def test_ceiling_cannot_be_reduced_below_approved(self):
        budget=self.create_budget().data
        req=self.request_expense(budget["id"],amount="550.00")
        self.assertEqual(self.decision(req.data["id"],"approve").status_code,200)
        self.as_user(self.cfo)
        lower=self.api.patch(f"/api/v1/branch-budgets/{budget['id']}/",{"ceiling":"500.00"},format="json")
        self.assertEqual(lower.status_code,400)
        updated=self.api.patch(f"/api/v1/branch-budgets/{budget['id']}/",{"ceiling":"700.00"},format="json")
        self.assertEqual(updated.status_code,200)
        self.assertEqual(updated.data["available"],"150.00")

    def test_freeze_budget_prevents_approval(self):
        budget=self.create_budget().data
        req=self.request_expense(budget["id"])
        self.as_user(self.cfo)
        frozen=self.api.patch(f"/api/v1/branch-budgets/{budget['id']}/",{"active":False},format="json")
        self.assertEqual(frozen.status_code,200)
        self.assertEqual(self.decision(req.data["id"],"approve").status_code,400)

    def test_settlement_only_after_approval_by_separate_finance_officer(self):
        budget=self.create_budget().data
        req=self.request_expense(budget["id"],amount="200.00")
        self.assertEqual(self.decision(req.data["id"],"settle",external_payment_reference="BANK-99").status_code,400)
        self.assertEqual(self.decision(req.data["id"],"approve",user=self.cfo).status_code,200)
        self.assertEqual(self.decision(req.data["id"],"settle",user=self.cfo,external_payment_reference="BANK-99").status_code,403)
        done=self.decision(req.data["id"],"settle",user=self.finance2,external_payment_reference="BANK-99")
        self.assertEqual(done.status_code,200,done.data)
        self.assertEqual(done.data["status"],"settled")
        self.assertEqual(models.ExpenseRequest.objects.get(pk=req.data["id"]).external_payment_reference,"BANK-99")
        self.assertEqual(self.api.get(f"/api/v1/branch-budgets/?organisation={self.org.pk}").status_code,200)

    def test_duplicate_external_disbursement_reference_rejected(self):
        budget=self.create_budget().data
        req1=self.request_expense(budget["id"],amount="100.00",reference="1")
        req2=self.request_expense(budget["id"],amount="100.00",reference="2")
        self.assertEqual(self.decision(req1.data["id"],"approve").status_code,200)
        self.assertEqual(self.decision(req2.data["id"],"approve").status_code,200)
        self.assertEqual(self.decision(req1.data["id"],"settle",user=self.finance2,external_payment_reference="BANK-88").status_code,200)
        duplicate=self.decision(req2.data["id"],"settle",user=self.finance2,external_payment_reference="BANK-88")
        self.assertEqual(duplicate.status_code,400)

    def test_rejection_requires_reason_and_cancellation_preserves_balance(self):
        budget=self.create_budget().data
        req=self.request_expense(budget["id"])
        self.assertEqual(self.decision(req.data["id"],"reject",decision_note="no").status_code,400)
        self.assertEqual(self.decision(req.data["id"],"reject",decision_note="Not within scope").status_code,200)
        req2=self.request_expense(budget["id"],reference="2")
        self.assertEqual(self.decision(req2.data["id"],"cancel",user=self.branch_mgr).status_code,200)
        self.as_user(self.cfo)
        totals=self.api.get(f"/api/v1/branch-budgets/?organisation={self.org.pk}").data[0]
        self.assertEqual(totals["committed"],"0.00")
        self.assertEqual(totals["pending"],"0.00")

    def test_cross_company_budget_not_selectable_and_no_unapproved_settlements(self):
        budget=self.create_budget().data
        self.as_user(self.foreign_mgr)
        result=self.api.post("/api/v1/branch-expenses/",{
            "budget":budget["id"],"vendor":"Vendor","purpose":"Something worth checking",
            "amount":"20.00",
        },format="json")
        self.assertEqual(result.status_code,403)
        self.assertEqual(models.ExpenseRequest.objects.count(),0)

    def test_invalid_amounts_rejected(self):
        for amount in ("0","-2","NaN","12.345","Infinity"):
            self.assertEqual(self.create_budget(amount=amount).status_code,400,amount)

    def test_existing_account_directory_is_tenant_only(self):
        self.as_user(self.ceo)
        response=self.api.get(f"/api/v1/branch-users/?organisation={self.org.pk}")
        self.assertEqual(response.status_code,200,response.data)
        usernames=[u["username"] for u in response.data]
        self.assertIn("local-guard",usernames)
        self.assertNotIn("foreign-manager",usernames)
        self.assertNotIn("not-in-company",usernames)
        self.assertNotIn("root-fake",usernames)
        self.as_user(self.branch_mgr)
        self.assertEqual(self.api.get(f"/api/v1/branch-users/?organisation={self.org.pk}").status_code,403)

    def test_hq_can_grant_existing_user_new_branch_role_and_revoke(self):
        self.as_user(self.ceo)
        result=self.api.post("/api/v1/branch-user-access/",{
            "organisation":self.org.pk,"user":self.branch_mgr.pk,"branch":self.branch.pk,"role":"hr"
        },format="json")
        self.assertEqual(result.status_code,201,result.data)
        self.assertTrue(models.AccessGrant.objects.filter(
            pk=result.data["id"],role="hr",branch=self.branch).exists())
        self.assertEqual(self.api.post("/api/v1/branch-user-access/",{
            "organisation":self.org.pk,"user":self.branch_mgr.pk,"branch":self.branch.pk,"role":"hr"
        },format="json").status_code,400)
        removed=self.api.delete(f"/api/v1/branch-user-access/{result.data['id']}/")
        self.assertEqual(removed.status_code,204)
        self.assertFalse(models.AccessGrant.objects.filter(pk=result.data["id"]).exists())

    def test_grants_cannot_change_self_or_cross_tenant(self):
        self.as_user(self.ceo)
        self.assertEqual(self.api.post("/api/v1/branch-user-access/",{
            "organisation":self.org.pk,"user":self.ceo.pk,"branch":self.branch.pk,"role":"admin"
        },format="json").status_code,403)
        self.assertEqual(self.api.post("/api/v1/branch-user-access/",{
            "organisation":self.org.pk,"user":self.foreign_mgr.pk,"branch":self.branch.pk,"role":"admin"
        },format="json").status_code,400)
        self.as_user(self.foreign_mgr)
        self.assertEqual(self.api.post("/api/v1/branch-user-access/",{
            "organisation":self.org.pk,"user":self.branch_mgr.pk,"branch":self.branch.pk,"role":"admin"
        },format="json").status_code,403)

    def test_employees_cannot_get_secondary_branch_access_without_transfer(self):
        self.as_user(self.ceo)
        result=self.api.post("/api/v1/branch-user-access/",{
            "organisation":self.org.pk,"user":self.new_guard.pk,"branch":self.branch_two.pk,"role":"operations"
        },format="json")
        self.assertEqual(result.status_code,400)
        self.assertFalse(models.AccessGrant.objects.filter(
            user=self.new_guard,branch=self.branch_two).exists())

    def test_no_corporate_grant_revocation_through_branch_api(self):
        grant=models.AccessGrant.objects.get(user=self.cfo,organisation=self.org,role="finance")
        self.as_user(self.ceo)
        self.assertEqual(self.api.delete(f"/api/v1/branch-user-access/{grant.pk}/").status_code,400)
        grant.refresh_from_db()

    def test_inactive_branch_cannot_receive_budget_approval(self):
        budget=self.create_budget().data
        req=self.request_expense(budget["id"])
        self.branch.status="inactive"
        self.branch.save(update_fields=["status"])
        blocked=self.decision(req.data["id"],"approve")
        self.assertEqual(blocked.status_code,400)
        self.assertEqual(models.ExpenseRequest.objects.get(pk=req.data["id"]).status,"pending")

    def test_other_company_cannot_adjust_budget_or_settle_expense(self):
        budget=self.create_budget().data
        req=self.request_expense(budget["id"])
        self.as_user(self.foreign_mgr)
        self.assertEqual(self.api.patch(
            f"/api/v1/branch-budgets/{budget['id']}/",{"ceiling":"2000.00"},format="json"
        ).status_code,403)
        self.assertEqual(self.decision(req.data["id"],"approve",user=self.foreign_mgr).status_code,403)
        self.assertEqual(models.ExpenseRequest.objects.get(pk=req.data["id"]).status,"pending")

    def test_approved_expenses_cannot_be_cancelled_or_reapproved(self):
        budget=self.create_budget().data
        req=self.request_expense(budget["id"])
        self.assertEqual(self.decision(req.data["id"],"approve").status_code,200)
        self.assertEqual(self.decision(req.data["id"],"approve",user=self.ceo).status_code,400)
        self.assertEqual(self.decision(req.data["id"],"cancel",user=self.branch_mgr).status_code,400)
        self.assertEqual(self.decision(req.data["id"],"reject",user=self.cfo).status_code,400)
        committed=self.api.get(f"/api/v1/branch-budgets/?organisation={self.org.pk}").data[0]["committed"]
        self.assertEqual(committed,"400.00")

    def test_branch_level_admin_cannot_grant_itself_or_others_elevated_access(self):
        self.as_user(self.branch_mgr2)
        response=self.api.post("/api/v1/branch-user-access/",{
            "organisation":self.org.pk,"user":self.branch_mgr.pk,
            "branch":self.branch_two.pk,"role":"admin",
        },format="json")
        self.assertEqual(response.status_code,403)
        self.assertEqual(self.api.get(f"/api/v1/branch-users/?organisation={self.org.pk}").status_code,403)

    def test_hq_existing_user_cannot_create_corporate_role_through_branch_api(self):
        self.as_user(self.ceo)
        response=self.api.post("/api/v1/branch-user-access/",{
            "organisation":self.org.pk,"user":self.branch_mgr.pk,
            "branch":self.branch.pk,"role":"executive",
        },format="json")
        self.assertEqual(response.status_code,400)
        self.assertFalse(models.AccessGrant.objects.filter(user=self.branch_mgr,role="executive").exists())
