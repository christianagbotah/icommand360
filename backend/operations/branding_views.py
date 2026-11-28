from django.shortcuts import get_object_or_404
from django.db import transaction
from django.db.models import F, Q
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
    if not user.is_authenticated or not user.is_active:
        raise PermissionDenied("Active account required.")
    if user.is_superuser:
        return get_object_or_404(models.Organisation, pk=organisation_id)
    grants = models.AccessGrant.objects.filter(user=user, organisation_id=organisation_id)
    for scope in ("branch", "region", "client", "site"):
        grants = grants.filter(Q(**{scope+"__isnull":True}) |
            Q(**{scope+"__organisation_id":F("organisation_id")}))
    grants = grants.filter(Q(branch__isnull=True) | Q(branch__status="active",
        region__isnull=True,client__isnull=True,site__isnull=True))
    if not grants.exists():
        raise PermissionDenied("This organisation is not available to your account.")
    return get_object_or_404(models.Organisation, pk=organisation_id)


def _can_edit(user,org):
    return user.is_active and (user.is_superuser or models.AccessGrant.objects.filter(
        user=user, organisation=org, role__in=["admin","executive"],
        branch__isnull=True,region__isnull=True,client__isnull=True,site__isnull=True).exists())


def _reply(data,status=200):
    response=Response(data,status=status)
    patch_cache_control(response,private=True,no_store=True)
    return response


@api_view(["GET", "PATCH"])
@permission_classes([permissions.IsAuthenticated])
def organisation_branding(request):
    raw=request.query_params.get("organisation_id","")
    if not raw.isascii() or not raw.isdecimal() or len(raw)>19 or not 0<int(raw)<2**63:
        raise ValidationError({"organisation_id":"A valid organisation ID is required."})
    org=_visible_org(request.user,int(raw))
    if request.method=="GET":
        # A read never creates a database row, even for an unconfigured tenant.
        brand=models.OrganisationBranding.objects.filter(organisation=org).first()
        return _reply(BrandSerializer(brand or models.OrganisationBranding(organisation=org)).data)
    if not _can_edit(request.user,org):
        raise PermissionDenied("Only the organisation administrator or executive may change branding.")
    if not isinstance(request.data,dict):
        raise ValidationError({"detail":"Submit a JSON object."})
    with transaction.atomic():
        # Serialize first creation as well as later revisions on the parent row.
        org=models.Organisation.objects.select_for_update().get(pk=org.pk)
        if not _can_edit(request.user,org):
            raise PermissionDenied("Branding permission changed.")
        brand=models.OrganisationBranding.objects.filter(organisation=org).first()
        current=BrandSerializer(brand).data["updated_at"] if brand else None
        payload=dict(request.data)
        # Legacy clients may omit the revision; the current studio always sends it.
        if "expected_updated_at" in payload and payload.pop("expected_updated_at")!=current:
            return _reply({"detail":"Company appearance changed. Refresh before saving."},409)
        unknown=set(payload)-set(BrandSerializer.Meta.fields)
        if unknown or set(payload)&set(BrandSerializer.Meta.read_only_fields):
            raise ValidationError({"detail":"Only editable branding fields are accepted."})
        if not payload:
            raise ValidationError({"detail":"Provide at least one editable field."})
        serializer=BrandSerializer(brand,data=payload,partial=True)
        serializer.is_valid(raise_exception=True)
        instance=brand or models.OrganisationBranding(organisation=org)
        for key,value in serializer.validated_data.items():
            setattr(instance,key,value)
        try:
            instance.full_clean()
        except DjangoValidationError as exc:
            raise ValidationError(exc.message_dict if hasattr(exc,"message_dict") else exc.messages)
        instance.save()
        models.AuditEvent.objects.create(actor=request.user,organisation=org,action="update",
            resource="OrganisationBranding",resource_id=str(org.pk),
            changes={"fields":sorted(serializer.validated_data.keys())})
        return _reply(BrandSerializer(instance).data)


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
