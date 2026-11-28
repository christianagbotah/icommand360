"""B05 optional cryptographic confirmation of a recorded code visit.

Feature is off by default. No client location, camera data or private keys are
accepted. Public demo personas are never eligible to act as trusted verifiers.
"""
from datetime import timedelta
import re
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError,transaction
from django.db.models import F,Q
from django.utils import timezone
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import ValidationError,PermissionDenied
from .branch_access import management_scopes,corporate_orgs
from .control_room_reporting_views import positive,reply,GHANA
from .ledger_views import text_field
from .models import (AccessGrant,AuditEvent,Deployment,Employee,PatrolVisit,PostProofChallenge,PostVerifierDevice,Site)
from .patrol_views import _officer_access,_valid_deployment
from .post_proof_crypto import public_key,challenge_message,verify_signature

EDIT={"admin","executive","operations"}
HQ={"admin","executive"}
DEMO="icommand360-demo"


def enabled(user):
    return bool(settings.IC_POST_PROOF_ENABLED and user.is_authenticated and user.is_active
        and not user.username.startswith("demo.") and get_user_model().objects.filter(pk=user.pk,is_active=True).exists())


def sites(user):
    orgs,branches=management_scopes(user,EDIT)
    return Site.objects.filter(Q(organisation_id__in=orgs)|Q(branch_id__in=branches),
        branch__status="active",status="active",branch__organisation_id=F("organisation_id"),
        client__organisation_id=F("organisation_id"),client__branch_id=F("branch_id"),
        region__organisation_id=F("organisation_id")).exclude(organisation__slug=DEMO)


def live_verifier(user,site):
    if not enabled(user) or site.branch_id is None or site.status!="active" or site.branch.status!="active" or site.organisation.slug==DEMO:
        return False
    if site.branch.organisation_id!=site.organisation_id or site.client.organisation_id!=site.organisation_id or site.client.branch_id!=site.branch_id:
        return False
    staff=Employee.objects.filter(user=user,organisation_id=site.organisation_id,branch_id=site.branch_id,
        role="supervisor",status="active")
    grant=AccessGrant.objects.filter(user=user,organisation_id=site.organisation_id,branch_id=site.branch_id,
        role="supervisor",region__isnull=True,site__isnull=True,client__isnull=True).exists()
    today=timezone.localdate(timezone=GHANA)
    return grant and Deployment.objects.filter(employee_id__in=staff.values("pk"),organisation_id=site.organisation_id,
        branch_id=site.branch_id,site=site,status="active",starts_on__lte=today).filter(
            Q(ends_on__isnull=True)|Q(ends_on__gte=today)).exists()


def _device_row(device,user):
    return {"id":device.pk,"site":device.site_id,"site_name":device.site.name,"label":device.label,
        "state":device.state,"verifier":device.verifier.username,"approval_reference":device.approval_reference,
        "can_review":device.state=="pending" and user.pk not in (device.requested_by_id,device.verifier_id)
        and device.site.organisation_id in corporate_orgs(user,HQ)}


def _audit(site,user,action,resource,pk,changes):
    AuditEvent.objects.create(organisation_id=site.organisation_id,actor=user,action=action,
        resource=resource,resource_id=str(pk),changes={"branch_id":site.branch_id,"site_id":site.pk,**changes})


@api_view(["GET","POST"])
@permission_classes([IsAuthenticated])
def devices(request):
    user=request.user
    if not enabled(user):return reply({"enabled":False,"results":[],"notice":"Independent post proof is disabled."}) if request.method=="GET" else reply({"detail":"Independent post proof is disabled."},403)
    if request.method=="GET":
        scope=sites(user)
        for field in ("organisation","branch"):
            raw=request.query_params.get(field)
            if raw is not None:scope=scope.filter(**{field+"_id":positive(raw,field)})
        rows=PostVerifierDevice.objects.filter(site_id__in=scope.values("pk")).select_related("site","verifier")
        page=positive(request.query_params.get("page","1"),"page",100000)
        return reply({"enabled":True,"results":[_device_row(d,user) for d in rows.order_by("-pk")[(page-1)*25:page*25]],
            "total":rows.count(),"sites":[{"id":s.pk,"name":s.name} for s in scope.order_by("pk")[:100]],
            "notice":"Pair only externally approved devices. Public keys are supplied by the device operator; never send a private key."})
    d=request.data
    if not isinstance(d,dict) or type(d.get("site")) is not int or not 0<d["site"]<2**63:
        raise ValidationError({"site":"Choose a site."})
    username=d.get("verifier")
    reference=d.get("approval_reference")
    if not isinstance(username,str) or not 1<=len(username)<=150 or not isinstance(reference,str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{5,79}",reference):
        raise ValidationError({"detail":"Enter a named supervisor and opaque external approval reference."})
    label=text_field(d.get("label"),"label",2,80)
    key=d.get("public_key")
    try:public_key(key)
    except ValueError as exc:raise ValidationError({"public_key":str(exc)})
    with transaction.atomic():
        site=sites(user).select_for_update(of=("self",)).filter(pk=d["site"]).first()
        if site is None:return reply({"detail":"Site not found."},404)
        verifier=get_user_model().objects.filter(username=username).first()
        if verifier is None or verifier.pk==user.pk or not live_verifier(verifier,site):
            return reply({"detail":"A separate active site-deployed supervisor is required."},409)
        try:
            with transaction.atomic():
                item=PostVerifierDevice.objects.create(site=site,verifier=verifier,label=label,public_key=key,
                    approval_reference=reference,requested_by=user)
        except IntegrityError:return reply({"detail":"This public key is already registered. Generate a new key for a new pairing."},409)
        _audit(site,user,"post_device_proposed","PostVerifierDevice",item.pk,{"verifier":verifier.pk})
        return reply(_device_row(item,user),201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def device_decision(request,device_id):
    user=request.user;d=request.data
    if not enabled(user):raise PermissionDenied("Independent post proof is disabled.")
    if not isinstance(d,dict) or d.get("action") not in ("approve","reject","revoke"):
        raise ValidationError({"action":"Choose approve, reject or revoke."})
    note=text_field(d.get("note"),"note",10,700)
    with transaction.atomic():
        item=PostVerifierDevice.objects.select_for_update(of=("self",)).select_related("site","verifier","requested_by").filter(
            pk=device_id,site_id__in=sites(user).values("pk")).first()
        if item is None:return reply({"detail":"Device not found."},404)
        site=item.site
        if d["action"]=="revoke":
            if item.state!="active":return reply({"detail":"Device is not active."},409)
            item.state="revoked";item.revoked_at=timezone.now();item.revoked_by=user
            item.save(update_fields=["state","revoked_at","revoked_by"])
        else:
            if item.state!="pending":return reply({"detail":"Device already reviewed."},409)
            if user.pk in (item.requested_by_id,item.verifier_id) or site.organisation_id not in corporate_orgs(user,HQ):
                return reply({"detail":"Independent head-office approval required."},403)
            if d["action"]=="approve" and (not live_verifier(item.verifier,site) or not sites(item.requested_by).filter(pk=site.pk).exists()):
                return reply({"detail":"Pairing authorization changed."},409)
            item.state="active" if d["action"]=="approve" else "rejected"
            item.reviewed_by=user;item.reviewed_at=timezone.now();item.review_note=note
            item.save(update_fields=["state","reviewed_by","reviewed_at","review_note"])
        _audit(site,user,"post_device_decided","PostVerifierDevice",item.pk,{"state":item.state,"note":note})
        return reply(_device_row(item,user))


def own_visits(user):
    return PatrolVisit.objects.filter(officer__user=user,officer__status="active",
        officer_id=F("round__officer_id"),checkpoint__route_id=F("round__route_id"),
        round__route__site__status="active",round__route__branch__status="active",
        round__route__site__branch_id=F("round__route__branch_id"),
        round__route__site__organisation_id=F("round__route__organisation_id"),
        officer__organisation_id=F("round__route__organisation_id"),
        officer__branch_id=F("round__route__branch_id")).exclude(round__route__organisation__slug=DEMO)


def _eligible_visit(user,visit,now):
    return (_officer_access(user,visit.round) and visit.officer_id==visit.round.officer_id
        and visit.checkpoint.route_id==visit.round.route_id and visit.checkpoint.active
        and visit.recorded_at<=now<=visit.recorded_at+timedelta(minutes=15)
        and _valid_deployment(visit.officer,visit.round.route,timezone.localdate(now,timezone=GHANA)))


def _message(item):
    return challenge_message(item.public_id,item.device_id,item.visit_id,item.device.site_id,
        item.issued_by_id,int(item.expires_at.timestamp()))


@api_view(["GET","POST"])
@permission_classes([IsAuthenticated])
def proofs(request):
    user=request.user
    if not enabled(user):return reply({"enabled":False,"visits":[],"notice":"Independent post proof is disabled."}) if request.method=="GET" else reply({"detail":"Independent post proof is disabled."},403)
    now=timezone.now()
    if request.method=="GET":
        visits=own_visits(user).filter(recorded_at__gte=now-timedelta(minutes=15)).select_related("round__route__site","round__officer","officer","checkpoint")
        for field in ("organisation","branch"):
            raw=request.query_params.get(field)
            if raw is not None:visits=visits.filter(**{"round__route__"+field+"_id":positive(raw,field)})
        rows=[]
        for visit in visits.order_by("-recorded_at")[:25]:
            if not _eligible_visit(user,visit,now):continue
            site=visit.round.route.site
            devices=PostVerifierDevice.objects.filter(site=site,state="active").exclude(verifier=user).select_related("verifier")
            rows.append({"id":visit.pk,"site":site.name,"checkpoint":visit.checkpoint.name,
                "confirmed":PostProofChallenge.objects.filter(visit=visit,consumed_at__isnull=False).exists(),
                "devices":[{"id":x.pk,"label":x.label} for x in devices.order_by("pk")[:20] if live_verifier(x.verifier,site)]})
        return reply({"enabled":True,"visits":rows,"notice":"Separate signature confirmation; does not establish physical presence."})
    d=request.data
    if not isinstance(d,dict) or any(type(d.get(k)) is not int or not 0<d[k]<2**63 for k in ("visit","device")):
        raise ValidationError({"detail":"Choose a recorded visit and paired verifier device."})
    with transaction.atomic():
        visit=own_visits(user).select_for_update(of=("self",)).select_related(
            "round__route__site","round__officer","officer","checkpoint").filter(pk=d["visit"]).first()
        if visit is None:return reply({"detail":"Visit not found."},404)
        now=timezone.now()
        if not _eligible_visit(user,visit,now):return reply({"detail":"Visit no longer eligible."},409)
        device=PostVerifierDevice.objects.select_for_update(of=("self",)).select_related("site","verifier").filter(
            pk=d["device"],site_id=visit.round.route.site_id,state="active").exclude(verifier=user).first()
        if device is None or not live_verifier(device.verifier,device.site):
            return reply({"detail":"Paired verifier not available."},409)
        if PostProofChallenge.objects.filter(visit=visit,consumed_at__isnull=False).exists():
            return reply({"detail":"This visit already has independent confirmation."},409)
        existing=PostProofChallenge.objects.filter(visit=visit,device=device,issued_by=user,expires_at__gt=now).first()
        if existing is not None:
            return reply({"challenge":str(existing.public_id),"message":_message(existing).decode("ascii"),"expires_at":existing.expires_at.isoformat(),"replayed":True})
        if PostProofChallenge.objects.filter(visit=visit).count()>=5:
            return reply({"detail":"Challenge limit reached for this visit."},429)
        deadline=min(now+timedelta(minutes=2),visit.recorded_at+timedelta(minutes=15))
        # Align the signed integer expiry and authoritative database timestamp.
        deadline=deadline.replace(microsecond=0)
        if deadline<=now:return reply({"detail":"Visit challenge window ended."},409)
        item=PostProofChallenge.objects.create(visit=visit,device=device,issued_by=user,expires_at=deadline)
        _audit(device.site,user,"post_proof_issued","PostProofChallenge",item.pk,{"visit":visit.pk,"device":device.pk})
        return reply({"challenge":str(item.public_id),"message":_message(item).decode("ascii"),"expires_at":deadline.isoformat(),"replayed":False},201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def confirm_proof(request,challenge_id):
    user=request.user;d=request.data
    if not enabled(user):raise PermissionDenied("Independent post proof is disabled.")
    if not isinstance(d,dict) or not isinstance(d.get("signature"),str) or len(d["signature"])!=86:
        raise ValidationError({"signature":"Provide a canonical Ed25519 signature."})
    with transaction.atomic():
        candidate=PostProofChallenge.objects.filter(public_id=challenge_id,device__verifier=user).first()
        if candidate is None:return reply({"detail":"Challenge not found."},404)
        visit=PatrolVisit.objects.select_for_update(of=("self",)).select_related(
            "round__route__site","round__officer","officer","checkpoint").get(pk=candidate.visit_id)
        device=PostVerifierDevice.objects.select_for_update(of=("self",)).select_related("site","verifier").get(pk=candidate.device_id)
        item=PostProofChallenge.objects.select_for_update(of=("self",)).select_related("issued_by").get(pk=candidate.pk)
        now=timezone.now()
        if device.verifier_id!=user.pk or item.issued_by_id==user.pk or device.state!="active" or not live_verifier(user,device.site):
            return reply({"detail":"Verifier no longer authorized."},403)
        if device.site_id!=visit.round.route.site_id or not enabled(item.issued_by) or not _eligible_visit(item.issued_by,visit,now):
            return reply({"detail":"Source duty no longer eligible."},409)
        if item.consumed_at is not None:
            return reply({"detail":"Challenge already consumed."},409)
        if now>=item.expires_at or PostProofChallenge.objects.filter(visit=visit,consumed_at__isnull=False).exists():
            return reply({"detail":"Challenge expired or visit already confirmed."},409)
        failures=AuditEvent.objects.filter(organisation_id=device.site.organisation_id,resource="PostProofChallenge",
            resource_id=str(item.pk),action="post_proof_signature_denied").count()
        if failures>=5:return reply({"detail":"Challenge signature attempt limit reached."},429)
        item.device=device
        if not verify_signature(device.public_key,d["signature"],_message(item)):
            _audit(device.site,user,"post_proof_signature_denied","PostProofChallenge",item.pk,{"device":device.pk})
            return reply({"detail":"Invalid device signature."},403)
        item.consumed_at=now;item.signature=d["signature"]
        item.save(update_fields=["consumed_at","signature"])
        _audit(device.site,user,"post_proof_confirmed","PostProofChallenge",item.pk,
            {"visit":visit.pk,"device":device.pk,"physical_presence_verified":False})
        return reply({"confirmed":True,"visit":visit.pk,"verification":"paired_device_signature_only","physical_presence_verified":False})
