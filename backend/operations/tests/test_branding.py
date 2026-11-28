from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient
from operations.models import Organisation, OrganisationBranding, AccessGrant, AuditEvent


class TenantBrandingTests(TestCase):
    def setUp(self):
        self.cedar = Organisation.objects.create(name="Cedar Integrated Security", slug="cedar")
        self.other = Organisation.objects.create(name="Another Security Co", slug="another-security")
        self.ceo = User.objects.create_user("cedar-ceo", password="ExampleLongPassword#987")
        self.guard = User.objects.create_user("cedar-guard", password="ExampleLongPassword#987")
        self.other_ceo = User.objects.create_user("other-ceo", password="ExampleLongPassword#987")
        AccessGrant.objects.create(user=self.ceo, organisation=self.cedar, role="executive")
        AccessGrant.objects.create(user=self.guard, organisation=self.cedar, role="guard")
        AccessGrant.objects.create(user=self.other_ceo, organisation=self.other, role="executive")
        self.api = APIClient()

    def test_ceo_can_update_theme_and_audit(self):
        self.api.force_authenticate(self.ceo)
        url=f"/api/v1/branding/?organisation_id={self.cedar.pk}"
        result=self.api.patch(url, {
            "display_name":"Cedar Security",
            "portal_accent":"#CA944B",
            "portal_sidebar":"#132139",
            "website_template":"executive",
            "website_hero_title":"Intelligent protection. Every day.",
        }, format="json")
        self.assertEqual(result.status_code,200, result.data)
        self.assertEqual(result.data["portal_accent"], "#CA944B")
        self.assertEqual(result.data["website_template"], "executive")
        self.assertEqual(AuditEvent.objects.filter(organisation=self.cedar, resource="OrganisationBranding").count(),1)
        self.assertEqual(OrganisationBranding.objects.get(organisation=self.cedar).display_name, "Cedar Security")

    def test_guard_can_view_but_cannot_edit_branding(self):
        url=f"/api/v1/branding/?organisation_id={self.cedar.pk}"
        self.api.force_authenticate(self.guard)
        self.assertEqual(self.api.get(url).status_code,200)
        self.assertEqual(self.api.patch(url,{"website_published": True},format="json").status_code,403)

    def test_other_tenant_cannot_view_or_update_cedar(self):
        url=f"/api/v1/branding/?organisation_id={self.cedar.pk}"
        self.api.force_authenticate(self.other_ceo)
        self.assertEqual(self.api.get(url).status_code,403)
        self.assertEqual(self.api.patch(url,{"portal_accent":"#123456"},format="json").status_code,403)

    def test_branding_rejects_bad_colors_urls_and_templates(self):
        self.api.force_authenticate(self.ceo)
        url=f"/api/v1/branding/?organisation_id={self.cedar.pk}"
        for payload in [
            {"portal_accent":"red; background:url(javascript:x)"},
            {"logo_url":"javascript:alert(1)"},
            {"logo_url":"http://insecure.example/logo.png"},
            {"website_template":"unknown"},
        ]:
            result=self.api.patch(url,payload,format="json")
            self.assertEqual(result.status_code,400, (payload,result.data))
        self.assertFalse(OrganisationBranding.objects.filter(organisation=self.cedar).exists())

    def test_services_are_company_specific_validated_and_published_only_when_opted_in(self):
        self.api.force_authenticate(self.ceo)
        url=f"/api/v1/branding/?organisation_id={self.cedar.pk}"
        valid=[{"title":"Guarding","description":"Professional guarding services"}]
        result=self.api.patch(url,{"website_services":valid},format="json")
        self.assertEqual(result.status_code,200,result.data)
        self.assertEqual(result.data["website_services"],valid)
        for bad in [[{"title":"A"*90,"description":"Too long"}], [{"title":"CCTV","description":"Alerts","secret":"extra"}], "not a list"]:
            self.assertEqual(self.api.patch(url,{"website_services":bad},format="json").status_code,400)
        self.assertFalse(OrganisationBranding.objects.get(organisation=self.cedar).website_published)
        self.api.force_authenticate(None)
        self.assertEqual(self.api.get("/api/v1/public-websites/cedar/").status_code,404)
        self.api.force_authenticate(self.ceo)
        self.assertEqual(self.api.patch(url,{"website_published":True},format="json").status_code,200)
        self.api.force_authenticate(None)
        self.assertEqual(self.api.get("/api/v1/public-websites/cedar/").data["website_services"],valid)

    def test_public_website_off_by_default_and_safe_when_published(self):
        public="/api/v1/public-websites/cedar/"
        self.api.force_authenticate(None)
        self.assertEqual(self.api.get(public).status_code,404)
        self.api.force_authenticate(self.ceo)
        response=self.api.patch(f"/api/v1/branding/?organisation_id={self.cedar.pk}",{
            "website_published":True,
            "website_hero_title":"Protected by Cedar",
            "website_tagline":"Local security experts",
        },format="json")
        self.assertEqual(response.status_code,200,response.data)
        self.api.force_authenticate(None)
        public_result=self.api.get(public)
        self.assertEqual(public_result.status_code,200)
        self.assertIn("no-store",public_result.headers["Cache-Control"])
        self.assertNotIn("employees", public_result.data)
        self.assertNotIn("contracts", public_result.data)
        self.assertNotIn("users", public_result.data)
        self.assertEqual(self.api.get("/api/v1/public-websites/another-security/").status_code,404)

    def test_scoped_executive_grant_cannot_mutate_company_brand(self):
        from operations.models import Region
        regional = User.objects.create_user("regional-ceo", password="ExampleLongPassword#987")
        region = Region.objects.create(organisation=self.cedar, code="GA", name="Greater Accra")
        AccessGrant.objects.create(user=regional, organisation=self.cedar, region=region, role="executive")
        self.api.force_authenticate(regional)
        url=f"/api/v1/branding/?organisation_id={self.cedar.pk}"
        self.assertEqual(self.api.get(url).status_code,200)
        self.assertEqual(self.api.patch(url,{"display_name":"Wrong"},format="json").status_code,403)

    def test_read_and_denied_update_do_not_provision_branding(self):
        url=f"/api/v1/branding/?organisation_id={self.cedar.pk}"
        self.api.force_authenticate(self.guard)
        result=self.api.get(url)
        self.assertEqual(result.status_code,200,result.data)
        self.assertIsNone(result.data["updated_at"])
        self.assertIn("no-store",result["Cache-Control"])
        self.assertEqual(self.api.patch(url,{"display_name":"Denied"},format="json").status_code,403)
        self.assertFalse(OrganisationBranding.objects.filter(organisation=self.cedar).exists())
        self.assertFalse(AuditEvent.objects.filter(resource="OrganisationBranding").exists())

    def test_revision_prevents_stale_publication_and_lost_updates(self):
        url=f"/api/v1/branding/?organisation_id={self.cedar.pk}"
        self.api.force_authenticate(self.ceo)
        first=self.api.patch(url,{"display_name":"Initial","expected_updated_at":None},format="json")
        self.assertEqual(first.status_code,200,first.data)
        revision=first.data["updated_at"]
        second=self.api.patch(url,{"display_name":"Newer","expected_updated_at":revision},format="json")
        self.assertEqual(second.status_code,200,second.data)
        stale=self.api.patch(url,{"website_published":True,"expected_updated_at":revision},format="json")
        self.assertEqual(stale.status_code,409,stale.data)
        brand=OrganisationBranding.objects.get(organisation=self.cedar)
        self.assertEqual(brand.display_name,"Newer")
        self.assertFalse(brand.website_published)
        self.assertEqual(AuditEvent.objects.filter(resource="OrganisationBranding").count(),2)

    def test_inactive_or_malformed_scope_cannot_read_branding(self):
        from operations.models import Branch
        foreign=Branch.objects.create(organisation=self.other,code="X",name="Other branch")
        AccessGrant.objects.filter(user=self.guard).update(branch=foreign)
        self.api.force_authenticate(self.guard)
        url=f"/api/v1/branding/?organisation_id={self.cedar.pk}"
        self.assertEqual(self.api.get(url).status_code,403)
        self.ceo.is_active=False
        self.ceo.save(update_fields=["is_active"])
        self.api.force_authenticate(self.ceo)
        self.assertEqual(self.api.get(url).status_code,403)


class ProvisioningTests(TestCase):
    def test_create_new_company_without_seeding_business_records(self):
        from django.core.management import call_command
        from operations.models import Client, Employee, Site
        call_command(
            "create_tenant", name="Sample Protective Services", slug="sample-protective",
            region="Greater Accra", region_code="GAR", template="command",
            verbosity=0,
        )
        tenant = Organisation.objects.get(slug="sample-protective")
        self.assertEqual(tenant.branding.website_template, "command")
        self.assertFalse(tenant.branding.website_published)
        self.assertEqual(tenant.clients.count(), 0)
        self.assertEqual(tenant.employees.count(), 0)
        self.assertEqual(tenant.sites.count(), 0)
        self.assertEqual(tenant.regions.count(), 1)

    def test_cannot_reuse_another_company_slug(self):
        from django.core.management import call_command
        from django.core.management.base import CommandError
        Organisation.objects.create(name="Original Security", slug="original")
        with self.assertRaises(CommandError):
            call_command("create_tenant", name="Impostor Security", slug="original", verbosity=0)
