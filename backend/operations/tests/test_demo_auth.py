import json
import os
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase

from operations.models import AccessGrant, Branch, Employee, Organisation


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
        self.assertEqual(len(r.json()["accounts"]), 6)
        self.assertTrue(any(x["username"]=="demo.supervisor" for x in r.json()["accounts"]))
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

    def test_supervisor_persona_provisioning_is_explicit_and_isolated(self):
        Employee.objects.create(
            organisation=self.org, branch=self.branch,
            employee_number="DEMO-SUP-001", first_name="Fictional", last_name="Supervisor",
            role=Employee.Role.SUPERVISOR, status=Employee.Status.ACTIVE,
        )
        call_command("provision_demo_responder",verbosity=0)
        self.assertFalse(get_user_model().objects.filter(username="demo.supervisor").exists())
        call_command("provision_demo_responder","--apply",verbosity=0)
        call_command("provision_demo_responder","--apply",verbosity=0)
        supervisor=get_user_model().objects.get(username="demo.supervisor")
        self.assertFalse(supervisor.has_usable_password())
        self.assertFalse(supervisor.is_superuser)
        self.assertFalse(supervisor.is_staff)
        self.assertEqual(AccessGrant.objects.filter(user=supervisor).count(),1)
        grant=AccessGrant.objects.get(user=supervisor)
        self.assertEqual(grant.organisation,self.org)
        self.assertEqual(grant.branch,self.branch)
        self.assertEqual(grant.role,AccessGrant.Role.SUPERVISOR)
        self.assertEqual(Employee.objects.filter(user=supervisor,organisation=self.org).count(),1)
        self.assertFalse(AccessGrant.objects.filter(user=supervisor,organisation=self.real_org).exists())
        with patch.dict(os.environ, {"ICOMMAND_PUBLIC_DEMO_ENABLED":"1"}):
            r=self.client.post("/api/v1/auth/demo-login/",data=json.dumps({"username":"demo.supervisor"}),
                               content_type="application/json")
        self.assertEqual(r.status_code,200,r.content)

    def test_normal_login_refuses_non_object_and_oversize_payload(self):
        for payload in ("null","[]","true","123",'"text"',"{}"*9000):
            with self.subTest(payload_type=payload[:12]):
                result=self.client.post("/api/v1/auth/login/",data=payload,content_type="application/json")
                self.assertEqual(result.status_code,400)
                self.assertNotIn("_auth_user_id",self.client.session)
        for payload in ({"username":"x"*151,"password":"x"},
                        {"username":"demo.accra","password":"x"*4097}):
            result=self.client.post("/api/v1/auth/login/",data=json.dumps(payload),content_type="application/json")
            self.assertEqual(result.status_code,400)

    def test_demo_rejects_malformed_cross_organisation_branch(self):
        other_branch=Branch.objects.create(organisation=self.real_org,code="ACC",name="Imported invalid scope")
        AccessGrant.objects.filter(user=self.demo).update(branch=other_branch)
        with patch.dict(os.environ, {"ICOMMAND_PUBLIC_DEMO_ENABLED":"1"}):
            result=self.client.post("/api/v1/auth/demo-login/",data='{"username":"demo.accra"}',content_type="application/json")
        self.assertEqual(result.status_code,503)
        self.assertNotIn("_auth_user_id",self.client.session)
