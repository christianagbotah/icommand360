from django.core.management.base import BaseCommand
from operations.models import Organisation, Region, OrganisationBranding

ALL_REGIONS = [
    ("AHA", "Ahafo"), ("ASH", "Ashanti"), ("BON", "Bono"), ("BOE", "Bono East"),
    ("CEN", "Central"), ("EAS", "Eastern"), ("GAR", "Greater Accra"),
    ("NER", "North East"), ("NOR", "Northern"), ("OTI", "Oti"),
    ("SAV", "Savannah"), ("UER", "Upper East"), ("UWR", "Upper West"),
    ("VOL", "Volta"), ("WES", "Western"), ("WNR", "Western North"),
]

class Command(BaseCommand):
    help = "Initialize an empty Cedar organisation and regional register. Does not add client or staff records."

    def add_arguments(self, parser):
        parser.add_argument("--all-regions", action="store_true", help="Add all 16 Ghana regions (default Greater Accra only)")

    def handle(self, *args, **options):
        org, created = Organisation.objects.get_or_create(slug="cedar-integrated-security",
            defaults={"name": "Cedar Integrated Security"})
        OrganisationBranding.objects.get_or_create(organisation=org, defaults={
            "display_name": "Cedar Integrated Security",
            "short_name": "Cedar",
            "website_hero_title": "Protecting what matters most.",
            "website_tagline": "Professional security services and trusted operational protection.",
        })
        regions = ALL_REGIONS if options["all_regions"] else [("GAR", "Greater Accra")]
        for code, name in regions:
            Region.objects.get_or_create(organisation=org, code=code, defaults={"name": name})
        self.stdout.write(self.style.SUCCESS(
            f"{'Created' if created else 'Found'} {org.name}; {len(regions)} regional record(s) ensured. No operational data seeded."))
