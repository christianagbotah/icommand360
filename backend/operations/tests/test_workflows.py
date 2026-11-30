from datetime import timedelta, date
import re
from urllib.parse import parse_qs, urlsplit
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from operations import models


class StaffMobilityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User=get_user_model()
        cls.org=models.Organisation.objects.create(name="One Company",slug="one-company")
        cls.other=models.Organisation.objects.create(name="Second Company",slug="second-company")
        cls.source=models.Branch.objects.create(organisation=cls.org,name="Tema",code="TMA")
        cls.dest=models.Branch.objects.create(organisation=cls.org,name="Kumasi",code="KSI")
        cls.other_branch=models.Branch.objects.get(organisation=cls.other,is_head_office=True)
        cls.hq_manager=User.objects.create_user("hq-hr",password="SecureTestingPass!23")
        cls.hq_approver=User.objects.create_user("hq-ceo",password="SecureTestingPass!23")
        cls.source_manager=User.objects.create_user("tema-manager",password="SecureTestingPass!23")
        cls.other_manager=User.objects.create_user("other-manager",password="SecureTestingPass!23")
        cls.staff_user=User.objects.create_user("field-guard",password="SecureTestingPass!23")
        models.AccessGrant.objects.create(user=cls.hq_manager,organisation=cls.org,role="hr")
        models.AccessGrant.objects.create(user=cls.hq_approver,organisation=cls.org,role="executive")
        models.AccessGrant.objects.create(user=cls.source_manager,organisation=cls.org,branch=cls.source,role="operations")
        models.AccessGrant.objects.create(user=cls.other_manager,organisation=cls.other,role="admin")
        models.AccessGrant.objects.create(user=cls.staff_user,organisation=cls.org,branch=cls.source,role="guard")
        cls.guard=models.Employee.objects.create(organisation=cls.org,branch=cls.source,
            employee_number="G-101",first_name="Afi",last_name="Mensah",
            role="guard",status="active",user=cls.staff_user)
        cls.region=models.Region.objects.create(organisation=cls.org,code="GA",name="Greater Accra")

    def setUp(self):
        self.api=APIClient()

    def request_transfer(self,requester=None,employee=None,to_branch=None):
        self.api.force_authenticate(user=requester or self.source_manager)
        return self.api.post("/api/v1/staff-transfers/",{
            "employee":(employee or self.guard).pk,
            "to_branch":(to_branch or self.dest).pk,
            "reason":"Transfer closer to new security contract",
        },format="json")

    def approve(self,transfer_id,decision="approve",user=None,note="Approved by head office"):
        self.api.force_authenticate(user=user or self.hq_approver)
        return self.api.post(f"/api/v1/staff-transfers/{transfer_id}/decision/",{
            "decision":decision,"decision_note":note
        },format="json")

    def test_manager_requests_and_hq_approves_and_preserves_self_service(self):
        response=self.request_transfer()
        self.assertEqual(response.status_code,201,response.data)
        self.assertEqual(response.data["status"],"pending")
        result=self.approve(response.data["id"])
        self.assertEqual(result.status_code,200,result.data)
        self.guard.refresh_from_db()
        self.assertEqual(self.guard.branch,self.dest)
        self.assertIsNone(self.guard.supervisor)
        self.assertTrue(models.AccessGrant.objects.filter(user=self.staff_user,branch=self.dest,role="guard").exists())
        self.assertFalse(models.AccessGrant.objects.filter(user=self.staff_user,branch=self.source).exists())
        self.assertTrue(models.AuditEvent.objects.filter(
            resource="StaffTransfer",action="approved").exists())

    def test_requester_cannot_approve_own_transfer(self):
        response=self.request_transfer(requester=self.hq_manager)
        self.assertEqual(response.status_code,201)
        decision=self.approve(response.data["id"],user=self.hq_manager)
        self.assertEqual(decision.status_code,403)
        self.assertEqual(models.StaffTransfer.objects.get(pk=response.data["id"]).status,"pending")

    def test_branch_manager_cannot_approve_and_other_company_cannot_approve(self):
        response=self.request_transfer()
        self.assertEqual(self.approve(response.data["id"],user=self.source_manager).status_code,403)
        self.assertEqual(self.approve(response.data["id"],user=self.other_manager).status_code,403)
        self.guard.refresh_from_db()
        self.assertEqual(self.guard.branch,self.source)

    def test_active_deployment_blocks_approval_no_partial_updates(self):
        client=models.Client.objects.create(organisation=self.org,branch=self.source,name="Local Customer")
        site=models.Site.objects.create(organisation=self.org,branch=self.source,client=client,region=self.region,
            name="Site A",code="S-A")
        models.Deployment.objects.create(organisation=self.org,branch=self.source,employee=self.guard,
            site=site,starts_on=date(2026,11,1),status="active")
        response=self.request_transfer()
        approval=self.approve(response.data["id"])
        self.assertEqual(approval.status_code,400)
        self.assertIn("clearance",approval.data)
        self.guard.refresh_from_db()
        self.assertEqual(self.guard.branch,self.source)
        self.assertEqual(models.StaffTransfer.objects.get(pk=response.data["id"]).status,"pending")

    def test_future_shift_blocks_approval(self):
        client=models.Client.objects.create(organisation=self.org,branch=self.source,name="Local Customer")
        site=models.Site.objects.create(organisation=self.org,branch=self.source,client=client,region=self.region,
            name="Site A",code="S-A")
        now=timezone.now()
        shift=models.Shift.objects.create(organisation=self.org,branch=self.source,site=site,
            starts_at=now+timedelta(hours=1),ends_at=now+timedelta(hours=9))
        models.ShiftAssignment.objects.create(employee=self.guard,shift=shift)
        response=self.request_transfer()
        result=self.approve(response.data["id"])
        self.assertEqual(result.status_code,400)
        self.assertIn("shifts",str(result.data).lower())

    def test_cross_tenant_transfer_and_multiple_pending_are_blocked(self):
        self.assertEqual(self.request_transfer(to_branch=self.other_branch).status_code,400)
        response=self.request_transfer()
        self.assertEqual(response.status_code,201)
        duplicate=self.request_transfer()
        self.assertEqual(duplicate.status_code,400)

    def test_direct_employee_patch_does_not_bypass_approval(self):
        self.api.force_authenticate(self.hq_approver)
        result=self.api.patch(f"/api/v1/employees/{self.guard.pk}/",
                              {"branch":self.dest.pk},format="json")
        self.assertEqual(result.status_code,400)
        self.guard.refresh_from_db()
        self.assertEqual(self.guard.branch,self.source)

    def test_rejection_does_not_change_staff_branch(self):
        response=self.request_transfer()
        result=self.approve(response.data["id"],decision="reject",note="No replacement for current role")
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.data["status"],"rejected")
        self.guard.refresh_from_db()
        self.assertEqual(self.guard.branch,self.source)
        self.assertEqual(self.approve(response.data["id"]).status_code,400)

    def test_transfer_does_not_migrate_historical_payslip(self):
        run=models.PayrollRun.objects.create(organisation=self.org,branch=self.source,
            period_month=date(2026,10,1),status="paid")
        slip=models.Payslip.objects.create(payroll_run=run,employee=self.guard,
            basic=100,allowances=0,deductions=0,net_pay=100)
        response=self.request_transfer()
        self.assertEqual(self.approve(response.data["id"]).status_code,200)
        slip.refresh_from_db()
        self.assertEqual(slip.payroll_run.branch,self.source)

    def test_elevated_source_branch_grant_not_carried_forward(self):
        models.AccessGrant.objects.create(user=self.staff_user,organisation=self.org,
            branch=self.source,role="admin")
        response=self.request_transfer()
        self.assertEqual(self.approve(response.data["id"]).status_code,200)
        self.assertFalse(models.AccessGrant.objects.filter(
            user=self.staff_user,branch=self.dest,role="admin").exists())

    def test_destination_names_only_and_tenant_protected(self):
        self.api.force_authenticate(self.source_manager)
        result=self.api.get(f"/api/v1/staff-transfer-destinations/?organisation={self.org.pk}")
        self.assertEqual(result.status_code,200)
        self.assertIn(self.dest.pk,[entry["id"] for entry in result.data])
        self.assertEqual(set(result.data[0].keys()),{"id","name","code"})
        another=self.api.get(f"/api/v1/staff-transfer-destinations/?organisation={self.other.pk}")
        self.assertEqual(another.status_code,403)

    def test_requester_can_cancel_pending_transfer_only(self):
        response=self.request_transfer()
        self.api.force_authenticate(self.source_manager)
        cancelled=self.api.post(f"/api/v1/staff-transfers/{response.data['id']}/decision/",{
            "decision":"cancel","decision_note":"Position retained locally"
        },format="json")
        self.assertEqual(cancelled.status_code,200)
        self.assertEqual(cancelled.data["status"],"cancelled")
        self.guard.refresh_from_db()
        self.assertEqual(self.guard.branch,self.source)

    def test_active_direct_reports_block_supervisor_transfer(self):
        leader=models.Employee.objects.create(organisation=self.org,branch=self.source,
            employee_number="SUP-01",first_name="Junior",last_name="Supervisor",role="supervisor",status="active")
        self.guard.supervisor=leader
        self.guard.save()
        response=self.request_transfer(employee=leader)
        result=self.approve(response.data["id"])
        self.assertEqual(result.status_code,400)
        self.assertIn("reports",str(result.data).lower())

    def test_corporate_grant_blocks_transfer_until_reviewed(self):
        models.AccessGrant.objects.create(user=self.staff_user,organisation=self.org,role="executive")
        transfer=self.request_transfer()
        self.assertEqual(transfer.status_code,201)
        denied=self.approve(transfer.data["id"])
        self.assertEqual(denied.status_code,400)
        self.assertIn("organisation-wide",str(denied.data))
        self.guard.refresh_from_db()
        self.assertEqual(self.guard.branch,self.source)

    def test_revoked_transfer_requester_cannot_be_approved(self):
        transfer=self.request_transfer()
        self.assertEqual(transfer.status_code,201,transfer.data)
        models.AccessGrant.objects.filter(user=self.source_manager).delete()
        denied=self.approve(transfer.data["id"])
        self.assertEqual(denied.status_code,400,denied.data)
        self.guard.refresh_from_db()
        self.assertEqual(self.guard.branch,self.source)
        self.assertEqual(self.approve(transfer.data["id"],decision="reject",note="Source authorization changed").status_code,200)

    def test_tagged_equipment_custody_blocks_staff_transfer(self):
        client=models.Client.objects.create(organisation=self.org,branch=self.source,name="Synthetic equipment client")
        site=models.Site.objects.create(organisation=self.org,branch=self.source,client=client,region=self.region,
            name="Synthetic equipment site",code="EQ-S")
        item=models.SiteEquipment.objects.create(organisation=self.org,branch=self.source,site=site,
            tag="EQ-TRANSFER-1",name="Synthetic radio",custodian=self.guard,registered_by=self.source_manager)
        transfer=self.request_transfer()
        self.assertEqual(transfer.status_code,201,transfer.data)
        denied=self.approve(transfer.data["id"])
        self.assertEqual(denied.status_code,400,denied.data)
        self.assertIn("equipment custody",str(denied.data).lower())
        item.refresh_from_db()
        self.assertEqual(item.custodian,self.guard)
        self.guard.refresh_from_db()
        self.assertEqual(self.guard.branch,self.source)

    def test_unresolved_historical_handover_blocks_staff_transfer(self):
        client=models.Client.objects.create(organisation=self.org,branch=self.source,name="Synthetic handover client")
        site=models.Site.objects.create(organisation=self.org,branch=self.source,client=client,region=self.region,
            name="Synthetic handover post",code="TR-HO")
        other=models.Employee.objects.create(organisation=self.org,branch=self.source,employee_number="G-102",
            first_name="Synthetic",last_name="Receiver",role="guard")
        now=timezone.now()
        outgoing=models.Shift.objects.create(organisation=self.org,branch=self.source,site=site,
            starts_at=now-timedelta(hours=20),ends_at=now-timedelta(hours=12))
        incoming=models.Shift.objects.create(organisation=self.org,branch=self.source,site=site,
            starts_at=now-timedelta(hours=12),ends_at=now-timedelta(hours=4))
        old=models.ShiftAssignment.objects.create(shift=outgoing,employee=self.guard)
        new=models.ShiftAssignment.objects.create(shift=incoming,employee=other)
        handover=models.ShiftHandover.objects.create(organisation=self.org,branch=self.source,site=site,
            outgoing=old,incoming=new,initiated_by=self.staff_user,outgoing_summary="Synthetic unresolved handover.")
        transfer=self.request_transfer()
        self.assertEqual(transfer.status_code,201,transfer.data)
        denied=self.approve(transfer.data["id"])
        self.assertEqual(denied.status_code,400,denied.data)
        self.assertIn("handovers",str(denied.data).lower())
        handover.refresh_from_db()
        self.assertEqual(handover.status,"pending_receiver")

    def test_employee_cannot_request_or_approve_own_transfer(self):
        models.AccessGrant.objects.create(user=self.staff_user,organisation=self.org,role="hr")
        self.assertEqual(self.request_transfer(requester=self.staff_user).status_code,403)
        transfer=self.request_transfer()
        self.assertEqual(transfer.status_code,201,transfer.data)
        self.assertEqual(self.approve(transfer.data["id"],user=self.staff_user).status_code,403)


class InvitationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org=models.Organisation.objects.create(name="Company Alpha",slug="company-alpha")
        cls.other=models.Organisation.objects.create(name="Company Beta",slug="company-beta")
        cls.branch=models.Branch.objects.create(organisation=cls.org,name="Accra Branch",code="GA")
        cls.other_branch=models.Branch.objects.get(organisation=cls.other,is_head_office=True)
        cls.admin=get_user_model().objects.create_user("alpha-ceo",password="ExampleSecurePass#24")
        cls.branch_admin=get_user_model().objects.create_user("alpha-local",password="ExampleSecurePass#24")
        models.AccessGrant.objects.create(user=cls.admin,organisation=cls.org,role="executive")
        models.AccessGrant.objects.create(user=cls.branch_admin,organisation=cls.org,branch=cls.branch,role="admin")
    def setUp(self):
        from django.core.cache import cache
        cache.clear()  # Each test gets a fresh anonymous invite-accept throttle budget.
        self.api=APIClient()
        self.api.force_authenticate(self.admin)

    def invite(self,email="manager@example.org",role="admin"):
        return self.api.post("/api/v1/branch-invitations/",{
            "branch":self.branch.pk,"email":email,"role":role
        },format="json")

    @override_settings(IC_BRANCH_INVITES_ENABLED=True,IC_PORTAL_ORIGIN="https://portal.example.org",
        IC_EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        EMAIL_HOST="smtp.example.org",DEFAULT_FROM_EMAIL="no-reply@example.org")
    def test_secure_invite_accept_single_use_and_branch_only_access(self):
        invite=self.invite()
        self.assertEqual(invite.status_code,201,invite.data)
        self.assertEqual(invite.data["status"],"pending")
        self.assertNotIn("token",invite.data)
        self.assertEqual(len(mail.outbox),1)
        body=mail.outbox[0].body
        self.assertIn("https://portal.example.org/join#token=",body)
        token=re.search(r"#token=([A-Za-z0-9_-]+)",body).group(1)
        self.assertNotIn(token,str(invite.data))
        self.api.force_authenticate(user=None)
        accept=self.api.post("/api/v1/branch-invitations/accept/",{
            "token":token,"username":"accra.manager","password":"NewStrongPassword!408",
        },format="json")
        self.assertEqual(accept.status_code,201,accept.data)
        user=get_user_model().objects.get(username="accra.manager")
        self.assertTrue(user.check_password("NewStrongPassword!408"))
        self.assertFalse(user.is_staff)
        self.assertEqual(list(models.AccessGrant.objects.filter(user=user).values_list(
            "organisation_id","branch_id","role")),[ (self.org.pk,self.branch.pk,"admin") ])
        self.assertEqual(self.api.post("/api/v1/branch-invitations/accept/",{
            "token":token,"username":"again","password":"NewStrongPassword!408"
        },format="json").status_code,400)

    def test_no_email_configuration_no_invitation(self):
        result=self.invite()
        self.assertEqual(result.status_code,400)
        self.assertEqual(models.BranchInvitation.objects.count(),0)

    @override_settings(IC_BRANCH_INVITES_ENABLED=True,IC_PORTAL_ORIGIN="https://portal.example.org",
        IC_EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        EMAIL_HOST="smtp.example.org",DEFAULT_FROM_EMAIL="no-reply@example.org")
    def test_branch_manager_cannot_invite_and_hq_cannot_invite_other_tenant(self):
        self.api.force_authenticate(self.branch_admin)
        self.assertEqual(self.invite().status_code,403)
        self.api.force_authenticate(self.admin)
        foreign=self.api.post("/api/v1/branch-invitations/",{
            "branch":self.other_branch.pk,"email":"other@example.org","role":"admin"
        },format="json")
        self.assertEqual(foreign.status_code,403)

    @override_settings(IC_BRANCH_INVITES_ENABLED=True,IC_PORTAL_ORIGIN="https://portal.example.org",
        IC_EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        EMAIL_HOST="smtp.example.org",DEFAULT_FROM_EMAIL="no-reply@example.org")
    def test_revoke_invite_blocks_accept(self):
        invited=self.invite()
        self.assertEqual(invited.status_code,201)
        token=re.search(r"#token=([A-Za-z0-9_-]+)",mail.outbox[0].body).group(1)
        response=self.api.post(f"/api/v1/branch-invitations/{invited.data['id']}/revoke/",{},format="json")
        self.assertEqual(response.status_code,200)
        self.api.force_authenticate(user=None)
        reject=self.api.post("/api/v1/branch-invitations/accept/",{
            "token":token,"username":"shouldnotexist","password":"NewStrongPassword!408"
        },format="json")
        self.assertEqual(reject.status_code,400)
        self.assertFalse(get_user_model().objects.filter(username="shouldnotexist").exists())



    @override_settings(IC_BRANCH_INVITES_ENABLED=True,IC_PORTAL_ORIGIN="https://portal.example.org",
        IC_EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        EMAIL_HOST="smtp.example.org",DEFAULT_FROM_EMAIL="no-reply@example.org")
    def test_expired_invitation_cannot_register(self):
        invited=self.invite(email="expire@example.org")
        self.assertEqual(invited.status_code,201)
        token=re.search(r"#token=([A-Za-z0-9_-]+)",mail.outbox[0].body).group(1)
        obj=models.BranchInvitation.objects.get(public_id=invited.data["id"])
        obj.expires_at=timezone.now()-timedelta(minutes=1)
        obj.save(update_fields=["expires_at"])
        self.api.force_authenticate(user=None)
        result=self.api.post("/api/v1/branch-invitations/accept/",{
            "token":token,"username":"expireduser","password":"NewStrongPassword!408"
        },format="json")
        self.assertEqual(result.status_code,400)
        self.assertFalse(get_user_model().objects.filter(username="expireduser").exists())

    @override_settings(IC_BRANCH_INVITES_ENABLED=True,IC_PORTAL_ORIGIN="http://insecure.example.org",
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        EMAIL_HOST="smtp.example.org",DEFAULT_FROM_EMAIL="no-reply@example.org")
    def test_http_portal_does_not_issue_invitations(self):
        self.assertEqual(self.invite(email="unsafe@example.org").status_code,400)
        self.assertFalse(models.BranchInvitation.objects.filter(email="unsafe@example.org").exists())
