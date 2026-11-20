from django.shortcuts import get_object_or_404
from django.db import transaction
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils.cache import patch_cache_control
from rest_framework import serializers, permissions
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from . import models


class BrandSerializer(serializers.ModelSerializer):
    organisation_id = serializers.IntegerField(read_only=True)
    organisation_name = serializers.CharField(source="organisation.name", read_only=True)

    class Meta:
        model = models.OrganisationBranding
        fields = [
            "organisation_id", "organisation_name",
            "display_name", "short_name", "logo_url",
            "portal_accent", "portal_sidebar", "portal_highlight",
            "website_template", "website_primary", "website_secondary",
            "website_hero_title", "website_tagline", "website_services", "website_email", "website_phone",
            "website_published", "updated_at",
        ]
        read_only_fields = ["organisation_id", "organisation_name", "updated_at"]


def _visible_org(user, organisation_id):
    if user.is_superuser:
        return get_object_or_404(models.Organisation, pk=organisation_id)
    org = models.Organisation.objects.filter(
        pk=organisation_id, access_grants__user=user).distinct().first()
    if org is None:
        raise PermissionDenied("This organisation is not available to your account.")
    return org


def _brand(org):
    branding, _ = models.OrganisationBranding.objects.get_or_create(organisation=org)
    return branding


@api_view(["GET", "PATCH"])
def organisation_branding(request):
    try:
        org_id = int(request.query_params.get("organisation_id", ""))
    except (ValueError, TypeError):
        raise ValidationError({"organisation_id": "A valid organisation ID is required."})
    org = _visible_org(request.user, org_id)
    brand = _brand(org)
    if request.method == "GET":
        return Response(BrandSerializer(brand).data)
    permitted = request.user.is_superuser or models.AccessGrant.objects.filter(
        user=request.user, organisation=org, role__in=["admin", "executive"], branch__isnull=True,
        region__isnull=True, client__isnull=True, site__isnull=True
    ).exists()
    if not permitted:
        raise PermissionDenied("Only the organisation administrator or executive may change branding.")
    with transaction.atomic():
        serializer = BrandSerializer(brand, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        instance = serializer.save()
        try:
            instance.full_clean()
        except DjangoValidationError as exc:
            raise ValidationError(exc.message_dict if hasattr(exc, "message_dict") else exc.messages)
        # Audit field names only: do not log logos, contact details or sensitive URLs.
        models.AuditEvent.objects.create(
            actor=request.user, organisation=org, action="update",
            resource="OrganisationBranding", resource_id=str(org.pk),
            changes={"fields": sorted(serializer.validated_data.keys())}
        )
        return Response(BrandSerializer(instance).data)


@api_view(["GET"])
@permission_classes([permissions.AllowAny])
def published_website(request, slug):
    """Explicitly published tenant marketing data only; no internal ERP information."""
    org = get_object_or_404(models.Organisation, slug=slug)
    brand = get_object_or_404(models.OrganisationBranding, organisation=org, website_published=True)
    response = Response({
        "slug": org.slug,
        "name": brand.display_name or org.name,
        "short_name": brand.short_name or org.name,
        "logo_url": brand.logo_url,
        "website_template": brand.website_template,
        "website_primary": brand.website_primary,
        "website_secondary": brand.website_secondary,
        "website_hero_title": brand.website_hero_title,
        "website_tagline": brand.website_tagline,
        "website_services": brand.website_services,
        "website_email": brand.website_email,
        "website_phone": brand.website_phone,
    })
    patch_cache_control(response, no_store=True)
    return response
