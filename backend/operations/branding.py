"""Tenant branding presets and safe, public website presentation choices.

Every organisation can choose a different portal identity and public-site template
without changing shared application code.
"""
from urllib.parse import urlsplit
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models

hex_color = RegexValidator(
    regex=r"^#[0-9a-fA-F]{6}$",
    message="Choose a six-digit hexadecimal color, for example #0E827D.",
)
TEMPLATE_CHOICES = [
    ("corporate", "Corporate Classic"),
    ("command", "Command Dark"),
    ("modern", "Modern Clean"),
    ("executive", "Executive Premium"),
]


class OrganisationBranding(models.Model):
    organisation = models.OneToOneField(
        "operations.Organisation", primary_key=True, on_delete=models.CASCADE,
        related_name="branding",
    )
    display_name = models.CharField(max_length=120, blank=True)
    short_name = models.CharField(max_length=40, blank=True)
    logo_url = models.URLField(max_length=500, blank=True)
    portal_accent = models.CharField(max_length=7, validators=[hex_color], default="#0E827D")
    portal_sidebar = models.CharField(max_length=7, validators=[hex_color], default="#15263A")
    portal_highlight = models.CharField(max_length=7, validators=[hex_color], default="#EAC280")
    website_template = models.CharField(max_length=24, choices=TEMPLATE_CHOICES, default="corporate")
    website_primary = models.CharField(max_length=7, validators=[hex_color], default="#102A43")
    website_secondary = models.CharField(max_length=7, validators=[hex_color], default="#0E827D")
    website_hero_title = models.CharField(max_length=160, blank=True)
    website_tagline = models.CharField(max_length=240, blank=True)
    website_services = models.JSONField(default=list, blank=True)
    website_email = models.EmailField(blank=True)
    website_phone = models.CharField(max_length=55, blank=True)
    website_published = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Organisation appearance"
        verbose_name_plural = "Organisation appearance"

    def clean(self):
        super().clean()
        if self.logo_url:
            try:
                url = urlsplit(self.logo_url)
                port = url.port
            except ValueError:
                raise ValidationError({"logo_url":"Invalid HTTPS image URL."})
            if port not in (None,443) or url.scheme != "https" or not url.hostname or url.username or url.password:
                raise ValidationError({"logo_url": "A public HTTPS image URL is required; embedded credentials are not allowed."})
        if self.short_name and len(self.short_name.strip()) < 2:
            raise ValidationError({"short_name": "Short name must contain at least two characters."})
        if not isinstance(self.website_services, list) or len(self.website_services)>6:
            raise ValidationError({"website_services":"Provide up to six service descriptions."})
        for item in self.website_services:
            if not isinstance(item, dict) or set(item.keys()) != {"title", "description"}:
                raise ValidationError({"website_services":"Services must have a title and description only."})
            title=item.get("title")
            description=item.get("description")
            if not isinstance(title,str) or not title.strip() or len(title)>65:
                raise ValidationError({"website_services":"Each service needs a title of 1–65 characters."})
            if not isinstance(description,str) or len(description)>180:
                raise ValidationError({"website_services":"Each service description must be under 180 characters."})

    def __str__(self):
        return f"{self.organisation.name} branding"
