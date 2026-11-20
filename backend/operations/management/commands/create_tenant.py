"""Provision a new tenant without seeding any customer, employee or financial data."""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.text import slugify
from operations.models import Organisation, Region, OrganisationBranding


class Command(BaseCommand):
    help = "Provision an independent iCommand360 organisation and its default appearance."

    def add_arguments(self, parser):
        parser.add_argument("--name", required=True, help="Legal or trading company name")
        parser.add_argument("--slug", required=True, help="Globally unique URL-safe company slug")
        parser.add_argument("--region", default="", help="Optional first operating region name")
        parser.add_argument("--region-code", default="", help="Optional code for first region")
        parser.add_argument("--template", default="corporate",
            choices=["corporate", "command", "modern", "executive"])

    @transaction.atomic
    def handle(self, *args, **options):
        name=options["name"].strip()
        slug=options["slug"].strip().lower()
        region=options["region"].strip()
        code=options["region_code"].strip().upper()
        if len(name)<3 or len(name)>200:
            raise CommandError("Company name must be between 3 and 200 characters.")
        if not slug or slug != slugify(slug) or len(slug)>50:
            raise CommandError("Slug must contain lowercase letters, numbers or hyphens.")
        if region and not code:
            raise CommandError("--region-code is required when --region is supplied.")
        if code and not region:
            raise CommandError("--region is required when --region-code is supplied.")
        org, created=Organisation.objects.get_or_create(
            slug=slug, defaults={"name":name}
        )
        if org.name != name:
            raise CommandError("This tenant slug is already reserved by a different organization.")
        _, brand_created=OrganisationBranding.objects.get_or_create(
            organisation=org,
            defaults={"display_name":name, "website_template":options["template"]}
        )
        if region:
            Region.objects.get_or_create(
                organisation=org, code=code, defaults={"name":region}
            )
        self.stdout.write(self.style.SUCCESS(
            f"Tenant {'created' if created else 'exists'}: {org.name} (ID {org.pk}); "
            f"appearance {'created' if brand_created else 'exists'}; "
            "no users, client data, employees or financial records added."
        ))
