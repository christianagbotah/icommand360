import uuid
from datetime import timedelta
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from operations.models import AccessGrant,AuditEvent,Branch,Client,Employee,Organisation,TenantPlanProposal,Invoice,Payment
from operations.control_room_reporting_views import GHANA


class TenantPlanTests(TestCase):
    def setUp(self):
        User=get_user_model()
        self.org=Organisation.objects.create(name="Synthetic commercial tenant",slug="synthetic-commercial")
        self.other=Organisation.objects.create(name="Synthetic other tenant",slug="synthetic-other")
        self.demo=Organisation.objects.create(name="Synthetic demo",slug="icommand360-demo")
        self.operator=User.objects.create_user("platform-operator",is_superuser=True,is_staff=True)
        self.reviewer=User.objects.create_user("platform-reviewer",is_superuser=True,is_staff=True)
        self.admin=User.objects.create_user("company-admin")
        self.other_admin=User.objects.create_user("other-admin")
        AccessGrant.objects.create(user=self.admin,organisation=self.org,role="admin")
        AccessGrant.objects.create(user=self.other_admin,organisation=self.other,role="admin")
        self.branch=Branch.objects.get(organisation=self.org,is_head_office=True)
        self.body={"organisation":self.org.pk,"expected_previous":None,"submission_id":str(uuid.uuid4()),
            "plan_code":"pilot-trial","mode":"trial","interval":"none","amount":"0.00","duration_days":30,
            "branch_limit":1,"employee_limit":10,"account_limit":1,"reason":"Synthetic terms for internal review."}
        self.api=APIClient();self.api.force_authenticate(user=self.operator)
        self.root="/api/v1/tenant-plans/"
        self.review={"action":"approve","note":"Independent synthetic review of terms."}

    def propose(self,**overrides):
        return self.api.post(self.root,{**self.body,**overrides},format="json")

    def decide(self,item,**overrides):
        return self.api.post(f"{self.root}{item}/decision/",{**self.review,**overrides},format="json")

    def test_two_platform_actors_and_company_scope(self):
        first=self.propose();self.assertEqual(first.status_code,201,first.data)
        pk=first.data["id"]
        self.assertTrue(self.propose().data["replayed"])
        self.assertEqual(self.propose(branch_limit=2).status_code,409)
        self.assertEqual(self.decide(pk).status_code,403)
        self.api.force_authenticate(user=self.admin)
        self.assertEqual(self.api.get(self.root,{"organisation":self.org.pk}).data["total"],0)
        self.assertEqual(self.propose().status_code,403)
        self.assertEqual(self.decide(pk).status_code,403)
        self.api.force_authenticate(user=self.other_admin)
        self.assertEqual(self.api.get(self.root,{"organisation":self.org.pk}).status_code,403)
        self.api.force_authenticate(user=self.reviewer)
        result=self.decide(pk);self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(result.data["state"],"approved")
        self.assertFalse(result.data["billed"])
        self.assertFalse(result.data["access_enforced"])
        self.assertEqual(self.decide(pk).status_code,409)
        self.api.force_authenticate(user=self.admin)
        state=self.api.get(self.root,{"organisation":self.org.pk}).data
        self.assertEqual(state["current"]["id"],pk)
        self.assertNotIn("reason",state["current"])
        self.assertEqual(state["usage"]["branches"]["state"],"at_limit")
        self.assertEqual(state["usage"]["accounts"]["state"],"at_limit")
        self.assertEqual(Invoice.objects.count(),0)
        self.assertEqual(Payment.objects.count(),0)

    def test_demo_and_stale_revision_and_revoked_authorizer(self):
        self.assertEqual(self.propose(organisation=self.demo.pk).status_code,409)
        first=self.propose();self.assertEqual(first.status_code,201,first.data)
        self.operator.is_superuser=False;self.operator.save(update_fields=["is_superuser"])
        self.api.force_authenticate(user=self.reviewer)
        self.assertEqual(self.decide(first.data["id"]).status_code,409)
        self.assertEqual(self.decide(first.data["id"],action="reject").status_code,200)
        self.operator.is_superuser=True;self.operator.save(update_fields=["is_superuser"])
        self.api.force_authenticate(user=self.operator)
        second=self.propose(submission_id=str(uuid.uuid4()))
        self.assertEqual(second.status_code,201,second.data)
        self.api.force_authenticate(user=self.reviewer)
        self.assertEqual(self.decide(second.data["id"]).status_code,200)
        self.api.force_authenticate(user=self.operator)
        self.assertEqual(self.propose(submission_id=str(uuid.uuid4())).status_code,409)
        third=self.propose(submission_id=str(uuid.uuid4()),expected_previous=second.data["id"])
        self.assertEqual(third.status_code,201,third.data)

    def test_initial_admin_activation_requires_approved_plan_and_dry_run(self):
        User=get_user_model()
        new=Organisation.objects.create(name="Synthetic new tenant",slug="synthetic-new")
        target=User.objects.create_user("verified-initial-admin",password="synthetic-test-password")
        opts={"organisation":new.slug,"user":target.username,"operator":self.operator.username,
            "reviewer":self.reviewer.username,"approval_reference":"CHANGE-TEST-001","verbosity":0}
        with self.assertRaises(CommandError):call_command("activate_tenant_admin",**opts)
        proposal=self.propose(organisation=new.pk)
        self.assertEqual(proposal.status_code,201,proposal.data)
        self.api.force_authenticate(user=self.reviewer)
        self.assertEqual(self.decide(proposal.data["id"]).status_code,200)
        call_command("activate_tenant_admin",**opts)
        self.assertFalse(AccessGrant.objects.filter(user=target).exists())
        call_command("activate_tenant_admin",apply=True,**opts)
        self.assertEqual(AccessGrant.objects.get(user=target).organisation,new)
        self.assertEqual(AccessGrant.objects.get(user=target).role,"admin")
        call_command("activate_tenant_admin",apply=True,**opts)
        self.assertEqual(AuditEvent.objects.filter(organisation=new,resource="TenantActivation").count(),1)
        self.assertEqual(AccessGrant.objects.filter(user=target).count(),1)

    def test_expiry_advisory_and_no_access_revocation(self):
        first=self.propose();self.assertEqual(first.status_code,201,first.data)
        self.api.force_authenticate(user=self.reviewer)
        self.assertEqual(self.decide(first.data["id"]).status_code,200)
        today=timezone.localdate(timezone=GHANA)
        TenantPlanProposal.objects.filter(pk=first.data["id"]).update(
            effective_on=today-timedelta(days=31),expires_on=today-timedelta(days=1))
        self.api.force_authenticate(user=self.admin)
        self.assertEqual(self.api.get(self.root,{"organisation":self.org.pk}).data["term_status"],"expired")
        self.assertTrue(AccessGrant.objects.filter(user=self.admin,organisation=self.org).exists())

    def test_initial_activation_refuses_existing_operational_records(self):
        User=get_user_model()
        new=Organisation.objects.create(name="Existing imported company",slug="synthetic-imported")
        branch=Branch.objects.create(organisation=new,name="Imported branch",code="IMP")
        Client.objects.create(organisation=new,branch=branch,name="Synthetic historical customer")
        target=User.objects.create_user("imported-activation-target",password="synthetic-test-password")
        proposal=self.propose(organisation=new.pk)
        self.assertEqual(proposal.status_code,201,proposal.data)
        self.api.force_authenticate(user=self.reviewer)
        self.assertEqual(self.decide(proposal.data["id"]).status_code,200)
        with self.assertRaises(CommandError):
            call_command("activate_tenant_admin",organisation=new.slug,user=target.username,
                operator=self.operator.username,reviewer=self.reviewer.username,
                approval_reference="CHANGE-TEST-002",apply=True,verbosity=0)
        self.assertFalse(AccessGrant.objects.filter(user=target).exists())

    def test_optional_provisioning_caps_do_not_suspend_existing_accounts(self):
        from django.test import override_settings
        proposal=self.propose(branch_limit=1,employee_limit=1,account_limit=1)
        self.assertEqual(proposal.status_code,201,proposal.data)
        self.api.force_authenticate(user=self.reviewer)
        self.assertEqual(self.decide(proposal.data["id"]).status_code,200)
        self.api.force_authenticate(user=self.admin)
        employee={"organisation":self.org.pk,"branch":self.branch.pk,"employee_number":"CAP-01",
            "first_name":"Synthetic","last_name":"Officer","role":"guard"}
        with override_settings(IC_TENANT_PROVISIONING_LIMITS_ENABLED=True):
            state=self.api.get(self.root,{"organisation":self.org.pk}).data
            self.assertTrue(state["provisioning_limits_enabled"])
            branch=self.api.post("/api/v1/branches/",{"organisation":self.org.pk,"name":"Extra","code":"EXTRA"},format="json")
            self.assertEqual(branch.status_code,400,branch.data)
            first=self.api.post("/api/v1/employees/",employee,format="json")
            self.assertEqual(first.status_code,201,first.data)
            second=self.api.post("/api/v1/employees/",{**employee,"employee_number":"CAP-02"},format="json")
            self.assertEqual(second.status_code,400,second.data)
            self.assertEqual(self.api.get("/api/v1/employees/").status_code,200)
            self.assertTrue(AccessGrant.objects.filter(user=self.admin,organisation=self.org).exists())
            # Historical inactive employees remain editable; activation consumes a slot.
            inactive=Employee.objects.create(organisation=self.org,branch=self.branch,employee_number="CAP-03",
                first_name="Synthetic",last_name="Inactive",role="guard",status="exited")
            denied=self.api.patch(f"/api/v1/employees/{inactive.pk}/",{"status":"active"},format="json")
            self.assertEqual(denied.status_code,400,denied.data)
            inactive.refresh_from_db()
            self.assertEqual(inactive.status,"exited")
        # Disabled by default, the rollout must not silently change old capacity.
        self.assertEqual(self.api.post("/api/v1/branches/",{"organisation":self.org.pk,"name":"Extra","code":"EXTRA"},format="json").status_code,201)

    def test_onboarding_is_scoped_read_only_and_does_not_certify_go_live(self):
        self.api.force_authenticate(user=self.admin)
        initial=AuditEvent.objects.count()
        result=self.api.get(self.root,{"organisation":self.org.pk})
        self.assertEqual(result.status_code,200,result.data)
        onboarding=result.data["onboarding"]
        states={x["code"]:x["state"] for x in onboarding["items"]}
        self.assertEqual(states["hq"],"configured")
        self.assertEqual(states["admin"],"configured")
        self.assertEqual(states["terms"],"missing")
        self.assertEqual(states["finance"],"missing")
        self.assertEqual(states["privacy"],"external_review")
        self.assertFalse(onboarding["production_approved"])
        self.assertEqual(AuditEvent.objects.count(),initial)
        self.assertEqual(self.api.get(self.root,{"organisation":self.other.pk}).status_code,403)

    def test_onboarding_excludes_platform_accounts_and_unrelated_tenant_grants(self):
        User=get_user_model()
        self.api.force_authenticate(user=self.operator)
        AccessGrant.objects.filter(organisation=self.org,user=self.admin).delete()
        AccessGrant.objects.create(organisation=self.org,user=self.operator,role="admin")
        AccessGrant.objects.create(organisation=self.other,user=self.reviewer,role="finance")
        result=self.api.get(self.root,{"organisation":self.org.pk})
        self.assertEqual(result.status_code,200,result.data)
        states={x["code"]:x["state"] for x in result.data["onboarding"]["items"]}
        self.assertEqual(states["admin"],"missing")
        self.assertEqual(states["finance"],"missing")
        self.assertFalse(result.data["onboarding"]["production_approved"])
        self.assertTrue(self.api.get(self.root,{"organisation":self.demo.pk}).data["onboarding"]["synthetic"])

    def test_onboarding_approved_current_terms_then_expiry(self):
        first=self.propose()
        self.assertEqual(first.status_code,201,first.data)
        self.api.force_authenticate(user=self.reviewer)
        self.assertEqual(self.decide(first.data["id"]).status_code,200)
        self.api.force_authenticate(user=self.admin)
        def term():
            data=self.api.get(self.root,{"organisation":self.org.pk}).data
            self.assertFalse(data["onboarding"]["production_approved"])
            return next(x["state"] for x in data["onboarding"]["items"] if x["code"]=="terms")
        self.assertEqual(term(),"configured")
        today=timezone.localdate(timezone=GHANA)
        TenantPlanProposal.objects.filter(pk=first.data["id"]).update(
            effective_on=today-timedelta(days=31),expires_on=today-timedelta(days=1))
        self.assertEqual(term(),"missing")
