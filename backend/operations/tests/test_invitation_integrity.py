import hashlib
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from operations.models import AccessGrant, Branch, BranchInvitation, Organisation


@override_settings(IC_BRANCH_INVITES_ENABLED=True, IC_PORTAL_ORIGIN="https://example.invalid",
                   DEFAULT_FROM_EMAIL="synthetic@example.invalid", EMAIL_HOST="example.invalid",
                   EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class InvitationIntegrityTests(TestCase):
    def setUp(self):
        self.org=Organisation.objects.create(name="Synthetic tenant",slug="invite-training")
        self.other=Organisation.objects.create(name="Synthetic other tenant",slug="invite-other")
        self.branch=Branch.objects.create(organisation=self.org,name="Main",code="INV-MAIN")
        self.foreign=Branch.objects.create(organisation=self.other,name="Other",code="INV-OTHER")
        self.author=get_user_model().objects.create_user("invite-hq-author")
        AccessGrant.objects.create(user=self.author,organisation=self.org,role="admin")
        self.secret="a"*43
        self.invite=BranchInvitation.objects.create(organisation=self.org,branch=self.branch,
            email="synthetic@example.invalid",role="finance",
            token_hash=hashlib.sha256(self.secret.encode()).hexdigest(),created_by=self.author,
            expires_at=timezone.now()+timedelta(hours=1))
        self.api=APIClient()
        self.root="/api/v1/branch-invitations/"
        self.body={"token":self.secret,"username":"synthetic-new-finance","password":"Synthetic!Long-Password-2026"}

    def accept(self):
        return self.api.post(self.root+"accept/",self.body,format="json")

    def test_valid_invitation_only_once(self):
        response=self.accept()
        self.assertEqual(response.status_code,201,response.data)
        self.assertIn("no-store",response["Cache-Control"])
        self.assertEqual(self.accept().status_code,400)
        user=get_user_model().objects.get(username=self.body["username"])
        self.assertTrue(AccessGrant.objects.filter(user=user,organisation=self.org,branch=self.branch,role="finance").exists())

    def test_revoked_authority_and_invalid_scope_fail_closed(self):
        AccessGrant.objects.filter(user=self.author).delete()
        self.assertEqual(self.accept().status_code,400)
        AccessGrant.objects.create(user=self.author,organisation=self.org,role="admin")
        BranchInvitation.objects.filter(pk=self.invite.pk).update(branch=self.foreign)
        self.assertEqual(self.accept().status_code,400)
        self.api.force_authenticate(user=self.author)
        self.assertEqual(self.api.get(self.root).data,[])
        self.assertFalse(get_user_model().objects.filter(username=self.body["username"]).exists())

    def test_demo_invite_and_malformed_requests_refused(self):
        Organisation.objects.filter(pk=self.org.pk).update(slug="icommand360-demo")
        self.assertEqual(self.accept().status_code,400)
        self.assertEqual(self.api.post(self.root+"accept/",[],format="json").status_code,400)
        self.api.force_authenticate(user=self.author)
        self.assertEqual(self.api.post(self.root,{"branch":self.branch.pk,"role":"finance",
            "email":"another@example.invalid"},format="json").status_code,403)
        self.assertFalse(get_user_model().objects.filter(username=self.body["username"]).exists())
