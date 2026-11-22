import json
import os
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from operations.models import AccessGrant, Branch, Organisation


class DemoAuthenticationTests(TestCase):
    def setUp(self):
        self.org = Organisation.objects.create(name="Demo Security", slug="icommand360-demo")
        self.real_org = Organisation.objects.create(name="Real Security", slug="cedar-integrated-security")
        self.demo = get_user_model().objects.create_user(username="demo.accra", password="SecretNeverOnPage!23")
        self.branch = Branch.objects.create(organisation=self.org, code="ACC", name="Accra Operations")
        AccessGrant.objects.create(user=self.demo, organisation=self.org, branch=self.branch, role="operations")

    def test_disabled_mode_exposes_no_demo_endpoint(self):
        with patch.dict(os.environ, {"ICOMMAND_PUBLIC_DEMO_ENABLED":"0"}):
            self.assertEqual(self.client.get("/api/v1/auth/demo-accounts/").status_code, 404)
            self.assertEqual(self.client.post("/api/v1/auth/demo-login/", data=json.dumps({"username":"demo.accra"}),
                                              content_type="application/json").status_code, 404)

    def test_public_catalogue_exposes_roles_not_passwords(self):
        with patch.dict(os.environ, {"ICOMMAND_PUBLIC_DEMO_ENABLED":"1"}):
            r = self.client.get("/api/v1/auth/demo-accounts/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()["accounts"]), 5)
        self.assertNotIn("password", r.content.decode().lower())

    def test_correct_scoped_account_can_enter_demo(self):
        with patch.dict(os.environ, {"ICOMMAND_PUBLIC_DEMO_ENABLED":"1"}):
            r = self.client.post("/api/v1/auth/demo-login/",data=json.dumps({"username":"demo.accra"}),
                                 content_type="application/json")
            who = self.client.get("/api/v1/me/")
            other = self.client.get("/api/v1/clients/?organisation="+str(self.real_org.id))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["demo"])
        self.assertEqual(who.json()["username"],"demo.accra")
        self.assertEqual(other.json()["count"],0)
        self.assertEqual(self.client.session.get("_auth_user_id"),str(self.demo.pk))

    def test_demologin_requires_csrf(self):
        client = Client(enforce_csrf_checks=True)
        with patch.dict(os.environ, {"ICOMMAND_PUBLIC_DEMO_ENABLED":"1"}):
            r = client.post("/api/v1/auth/demo-login/", data='{"username":"demo.accra"}',
                            content_type="application/json")
        self.assertEqual(r.status_code,403)

    def test_unknown_persona_and_cross_tenant_grants_are_blocked(self):
        with patch.dict(os.environ, {"ICOMMAND_PUBLIC_DEMO_ENABLED":"1"}):
            r = self.client.post("/api/v1/auth/demo-login/",data='{"username":"nonexistent"}',
                                 content_type="application/json")
            self.assertEqual(r.status_code,400)
            AccessGrant.objects.create(user=self.demo,organisation=self.real_org,role="executive")
            r = self.client.post("/api/v1/auth/demo-login/",data='{"username":"demo.accra"}',
                                 content_type="application/json")
            self.assertEqual(r.status_code,503)

    def test_inactive_account_cannot_enter_demo(self):
        self.demo.is_active=False
        self.demo.save(update_fields=["is_active"])
        with patch.dict(os.environ, {"ICOMMAND_PUBLIC_DEMO_ENABLED":"1"}):
            r = self.client.post("/api/v1/auth/demo-login/",data='{"username":"demo.accra"}',
                                 content_type="application/json")
        self.assertEqual(r.status_code,503)
