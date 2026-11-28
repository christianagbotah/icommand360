"""Approved site configuration for an optional local-only location preview.

There is intentionally no endpoint for submitting device coordinates, accuracy,
distance or the computed result. No attendance mutation or location history.
"""
from datetime import timedelta
from decimal import Decimal
import re
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import F,Q
from django.utils import timezone
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import ValidationError,PermissionDenied
from .branch_access import management_scopes,corporate_orgs
from .control_room_reporting_views import GHANA,day,positive,reply
from .duty_access import current_guard_assignments
from .ledger_views import text_field
from .models import AuditEvent,Site,SiteLocationPolicy

EDIT={"admin","executive","operations"}
HQ={"admin","executive"}


def enabled(user):
    return bool(settings.IC_LOCAL_LOCATION_PREVIEW_ENABLED and user.is_authenticated and user.is_active
        and not user.username.startswith("demo.") and get_user_model().objects.filter(pk=user.pk,is_active=True).exists())


def valid_sites():
    return Site.objects.filter(status="active",branch__status="active",
        branch__organisation_id=F("organisation_id"),client__organisation_id=F("organisation_id"),
        client__branch_id=F("branch_id"),region__organisation_id=F("organisation_id")).exclude(organisation__slug="icommand360-demo")


def sites(user):
    orgs,branches=management_scopes(user,EDIT)
    return valid_sites().filter(Q(organisation_id__in=orgs)|Q(branch_id__in=branches))


def coordinate(value,limit):
    if not isinstance(value,str) or not re.fullmatch(r"-?[0-9]{1,3}(?:\.[0-9]{1,6})?",value):
        raise ValidationError({"coordinate":"Use a decimal string with at most six decimal places."})
    number=Decimal(value)
    if not -limit<=number<=limit:
        raise ValidationError({"coordinate":"Coordinate outside allowed range."})
    return number


def _row(item,user):
    return {"id":item.pk,"site":item.site_id,"site_name":item.site.name,
        "latitude":format(item.latitude,".6f"),"longitude":format(item.longitude,".6f"),
        "radius_m":item.radius_m,"max_accuracy_m":item.max_accuracy_m,
        "effective_on":item.effective_on.isoformat(),"expires_on":item.expires_on.isoformat(),
        "approval_reference":item.approval_reference,"state":item.state,"review_note":item.review_note,
        "can_review":item.state=="pending" and item.requested_by_id!=user.pk and item.site.organisation_id in corporate_orgs(user,HQ),
        "officer_location_retention_days":0}


def _audit(item,user,action,note=None):
    AuditEvent.objects.create(organisation_id=item.site.organisation_id,actor=user,
        resource="SiteLocationPolicy",resource_id=str(item.pk),action=action,
        changes={"site_id":item.site_id,"branch_id":item.site.branch_id,"state":item.state,
            "officer_location_retention_days":0,**({"decision_note":note} if note else {})})


@api_view(["GET","POST"])
@permission_classes([IsAuthenticated])
def policies(request):
    user=request.user
    if not enabled(user):return reply({"enabled":False,"results":[],"notice":"Local-only location preview is disabled pending policy approval."}) if request.method=="GET" else reply({"detail":"Location preview is disabled."},403)
    scope=sites(user)
    today=timezone.localdate(timezone=GHANA)
    if request.method=="GET":
        for field in ("organisation","branch"):
            raw=request.query_params.get(field)
            if raw is not None:scope=scope.filter(**{field+"_id":positive(raw,field)})
        page=positive(request.query_params.get("page","1"),"page",100000)
        qs=SiteLocationPolicy.objects.filter(site_id__in=scope.values("pk")).select_related("site")
        return reply({"enabled":True,"results":[_row(r,user) for r in qs.order_by("-pk")[(page-1)*25:page*25]],
            "total":qs.count(),"sites":[{"id":s.pk,"name":s.name} for s in scope.order_by("pk")[:100]],
            "notice":"Site center configuration only. Officer location and preview results are never sent or retained. Review consent, purpose and approved location policy outside the app before activation."})
    d=request.data
    if not isinstance(d,dict) or type(d.get("site")) is not int or not 0<d["site"]<2**63:
        raise ValidationError({"site":"Choose a site."})
    allowed={"site","latitude","longitude","radius_m","max_accuracy_m","effective_on","expires_on","approval_reference"}
    if set(d)!=allowed:
        raise ValidationError({"detail":"Only site policy configuration fields are allowed."})
    lat,lon=coordinate(d["latitude"],90),coordinate(d["longitude"],180)
    radius,accuracy=d["radius_m"],d["max_accuracy_m"]
    if type(radius) is not int or type(accuracy) is not int or not 25<=radius<=5000 or not 1<=accuracy<=min(radius,1000):
        raise ValidationError({"detail":"Radius must be 25–5000 metres; accuracy 1–1000 and no greater than radius."})
    start,end=day(d["effective_on"],"effective_on"),day(d["expires_on"],"expires_on")
    if not today<=start<end<=today+timedelta(days=366):
        raise ValidationError({"detail":"Choose a future or current start and exclusive expiry within one year."})
    ref=d["approval_reference"]
    if not isinstance(ref,str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{5,79}",ref):
        raise ValidationError({"approval_reference":"Provide an opaque externally approved policy reference."})
    with transaction.atomic():
        site=scope.select_for_update(of=("self",)).filter(pk=d["site"]).first()
        if site is None:return reply({"detail":"Site not found."},404)
        if SiteLocationPolicy.objects.filter(site=site,state="pending").exists():
            return reply({"detail":"A policy is already pending review."},409)
        item=SiteLocationPolicy.objects.create(site=site,latitude=lat,longitude=lon,radius_m=radius,
            max_accuracy_m=accuracy,effective_on=start,expires_on=end,approval_reference=ref,requested_by=user)
        _audit(item,user,"site_location_policy_proposed")
        return reply(_row(item,user),201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def decide(request,policy_id):
    user=request.user;d=request.data
    if not enabled(user):raise PermissionDenied("Location preview is disabled.")
    if not isinstance(d,dict) or d.get("action") not in ("approve","reject","revoke"):
        raise ValidationError({"action":"Choose approve, reject or revoke."})
    note=text_field(d.get("note"),"note",10,700)
    with transaction.atomic():
        scope=sites(user)
        site_id=SiteLocationPolicy.objects.filter(pk=policy_id,site_id__in=scope.values("pk")).values_list("site_id",flat=True).first()
        site=scope.select_for_update(of=("self",)).filter(pk=site_id).first()
        if site is None:return reply({"detail":"Policy not found."},404)
        item=SiteLocationPolicy.objects.select_for_update(of=("self",)).select_related("site","requested_by").get(pk=policy_id)
        if d["action"]=="revoke":
            if item.state!="approved":return reply({"detail":"Policy not approved."},409)
            item.state="revoked";item.revoked_by=user;item.revoked_at=timezone.now()
            item.save(update_fields=["state","revoked_by","revoked_at"])
        else:
            if item.state!="pending":return reply({"detail":"Policy already decided."},409)
            if user.pk==item.requested_by_id or site.organisation_id not in corporate_orgs(user,HQ):
                return reply({"detail":"Independent head-office policy review required."},403)
            if d["action"]=="approve":
                if not sites(item.requested_by).filter(pk=site.pk).exists() or item.expires_on<=timezone.localdate(timezone=GHANA):
                    return reply({"detail":"Policy authorization or validity changed."},409)
                if SiteLocationPolicy.objects.filter(site=site,state="approved").exists():
                    return reply({"detail":"Revoke the previous approved policy first."},409)
            item.state="approved" if d["action"]=="approve" else "rejected"
            item.reviewed_by=user;item.reviewed_at=timezone.now();item.review_note=note
            item.save(update_fields=["state","reviewed_by","reviewed_at","review_note"])
        _audit(item,user,"site_location_policy_decided",note)
        return reply(_row(item,user))


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def duty_policy(request,assignment_id):
    user=request.user
    if not enabled(user):return reply({"enabled":False,"notice":"Local-only location preview is disabled."})
    now=timezone.now();today=timezone.localdate(now,timezone=GHANA)
    duty=current_guard_assignments(user).filter(pk=assignment_id,
        shift__site_id__in=valid_sites().values("pk"),
        shift__starts_at__lte=now+timedelta(hours=1),shift__ends_at__gte=now-timedelta(hours=1)).select_related("shift").first()
    if duty is None:return reply({"detail":"Current duty not found."},404)
    item=SiteLocationPolicy.objects.filter(site_id=duty.shift.site_id,state="approved",
        effective_on__lte=today,expires_on__gt=today,reviewed_by__isnull=False,reviewed_at__isnull=False
        ).exclude(reviewed_by_id=F("requested_by_id")).first()
    if item is None:return reply({"enabled":False,"notice":"No current independently approved policy for this duty."})
    return reply({"enabled":True,"policy":{"latitude":float(item.latitude),"longitude":float(item.longitude),
        "radius_m":item.radius_m,"max_accuracy_m":item.max_accuracy_m,
        "valid_until":(now+timedelta(minutes=2)).isoformat()},"notice":"Optional one-time device preview only. No coordinates or result are uploaded or stored. Location can be inaccurate or spoofed; attendance remains independent."})
