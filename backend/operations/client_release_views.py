"""Minimal client-approved status summaries, behind explicit site and policy gates.

No incident narrative, officer identity, schedule, evidence, attachment, source
identifier or contact details are included in the client response.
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
from .control_room_reporting_views import GHANA,day,positive,reply
from .ledger_views import text_field
from .models import AccessGrant,AuditEvent,ClientServiceRelease,Contract,Employee,Incident,ShiftHandover,Site

EDIT={"admin","executive","operations"}
HQ={"admin","executive"}
DEMO="icommand360-demo"


def enabled(user):
    return bool(settings.IC_CLIENT_SERVICE_RELEASE_ENABLED and user.is_authenticated and user.is_active
        and not user.username.startswith("demo.") and get_user_model().objects.filter(pk=user.pk,is_active=True).exists())


def valid_sites():
    return Site.objects.filter(status="active",branch__status="active",client__status="active",
        branch__organisation_id=F("organisation_id"),client__organisation_id=F("organisation_id"),
        client__branch_id=F("branch_id"),region__organisation_id=F("organisation_id")).exclude(organisation__slug=DEMO)


def manager_sites(user):
    orgs,branches=management_scopes(user,EDIT)
    return valid_sites().filter(Q(organisation_id__in=orgs)|Q(branch_id__in=branches))


def client_sites(user):
    # Explicit client-only named accounts; never infer site permission from a
    # general client/company grant, an employee role or a privileged account.
    if not enabled(user) or user.is_staff or user.is_superuser or Employee.objects.filter(user=user).exists():
        return Site.objects.none()
    grants=AccessGrant.objects.filter(user=user)
    if grants.exclude(role="client",branch__isnull=True,region__isnull=True,
        site__isnull=False,client__isnull=False).exists():
        return Site.objects.none()
    grants=grants.filter(role="client",site__organisation_id=F("organisation_id"),
        client__organisation_id=F("organisation_id"),site__client_id=F("client_id"))
    return valid_sites().filter(pk__in=grants.values("site_id"))


def contract_for(site,today):
    return Contract.objects.filter(organisation_id=site.organisation_id,branch_id=site.branch_id,
        client_id=site.client_id,status="active",signed_on__isnull=False,signed_on__lte=today,
        starts_on__lte=today,ends_on__gte=today)


def _source_qs(site,kind):
    if kind=="handover":
        now=timezone.now()
        return ShiftHandover.objects.filter(organisation_id=site.organisation_id,branch_id=site.branch_id,site=site,
            status="approved",received_at__isnull=False,reviewed_at__isnull=False,reviewed_by__isnull=False,receiver__isnull=False,
            outgoing__shift__ends_at__lte=now,incoming__shift__ends_at__lte=now,
            outgoing__shift__site_id=site.pk,incoming__shift__site_id=site.pk,
            outgoing__shift__organisation_id=site.organisation_id,incoming__shift__organisation_id=site.organisation_id,
            outgoing__shift__branch_id=site.branch_id,incoming__shift__branch_id=site.branch_id,
            outgoing__employee__organisation_id=site.organisation_id,incoming__employee__organisation_id=site.organisation_id,
            outgoing__employee__branch_id=site.branch_id,incoming__employee__branch_id=site.branch_id
            ).exclude(reviewed_by_id=F("initiated_by_id")).exclude(reviewed_by_id=F("receiver_id"))
    return Incident.objects.filter(organisation_id=site.organisation_id,branch_id=site.branch_id,site=site,
        status__in=["resolved","closed"],occurred_at__lte=timezone.now())


def _service_day(source,kind):
    moment=source.reviewed_at if kind=="handover" else source.occurred_at
    return timezone.localtime(moment,GHANA).date()


def _kind(item):
    return "handover" if item.handover_id else "incident"


def _source_id(item):
    return item.handover_id or item.incident_id


def _valid(item,today):
    if item.expires_on<=today or not valid_sites().filter(pk=item.site_id).exists():
        return False
    contract=contract_for(item.site,today).filter(pk=item.contract_id,starts_on__lte=item.service_day,
        ends_on__gte=item.service_day,ends_on__gte=today).first()
    if contract is None or item.expires_on>contract.ends_on+timedelta(days=1):
        return False
    return _source_qs(item.site,_kind(item)).filter(pk=_source_id(item),updated_at=item.source_revision,
        status=item.source_state).exists()


def _staff_row(item,user):
    return {"id":item.pk,"site":item.site_id,"site_name":item.site.name,"kind":_kind(item),
        "source_id":_source_id(item),"service_day":item.service_day.isoformat(),
        "contract":item.contract_id,"state":item.state,"source_state":item.source_state,
        "approval_reference":item.approval_reference,"expires_on":item.expires_on.isoformat(),
        "review_note":item.review_note,"can_review":item.state=="pending" and item.requested_by_id!=user.pk and
        item.site.organisation_id in corporate_orgs(user,HQ)}


def _client_row(item):
    # Deliberate allowlist; never serialize model or source directly.
    return {"site":item.site.name,"day":item.service_day.isoformat(),
        "category":"handover_continuity" if item.handover_id else "incident_status",
        "status":"internally_reviewed_handover" if item.handover_id else
            "internally_closed_incident" if item.source_state=="closed" else "internally_resolved_incident"}


def _audit(item,user,action,note=None):
    AuditEvent.objects.create(organisation_id=item.site.organisation_id,actor=user,
        resource="ClientServiceRelease",resource_id=str(item.pk),action=action,
        changes={"site_id":item.site_id,"branch_id":item.site.branch_id,"kind":_kind(item),"state":item.state,
            "source_id":_source_id(item),"contract_id":item.contract_id,"minimal_status_only":True,
            **({"decision_note":note} if note is not None else {})})


@api_view(["GET","POST"])
@permission_classes([IsAuthenticated])
def releases(request):
    user=request.user
    if not enabled(user):
        return reply({"enabled":False,"results":[],"notice":"Client sharing is disabled pending independently approved policy."}) if request.method=="GET" else reply({"detail":"Client sharing is disabled."},403)
    today=timezone.localdate(timezone=GHANA)
    scope=manager_sites(user)
    if request.method=="GET":
        for field in ("organisation","branch"):
            value=request.query_params.get(field)
            if value is not None:scope=scope.filter(**{field+"_id":positive(value,field)})
        qs=ClientServiceRelease.objects.filter(site_id__in=scope.values("pk")).select_related("site")
        page=positive(request.query_params.get("page","1"),"page",100000)
        result={"enabled":True,"results":[_staff_row(r,user) for r in qs.order_by("-pk")[(page-1)*25:page*25]],
            "total":qs.count(),"sites":[{"id":s.pk,"name":s.name} for s in scope.order_by("pk")[:100]],
            "notice":"Only ended approved handovers and resolved/closed incident status can be proposed. External contract, consent and retention approval must be verified before release."}
        raw=request.query_params.get("site")
        if raw is not None:
            site=scope.filter(pk=positive(raw,"site")).first()
            if site is None:return reply({"detail":"Site not found."},404)
            contracts=contract_for(site,today).order_by("-starts_on","pk")[:100]
            result["contracts"]=[{"id":c.pk,"number":c.contract_number,"ends_on":c.ends_on.isoformat()} for c in contracts]
            result["sources"]=[]
            for kind in ("handover","incident"):
                source=_source_qs(site,kind)
                active=ClientServiceRelease.objects.filter(state__in=["pending","approved"]).exclude(**{kind+"__isnull":True})
                source=source.exclude(pk__in=active.values(kind+"_id")).order_by("-pk")[:50]
                result["sources"] += [{"kind":kind,"id":r.pk,"day":_service_day(r,kind).isoformat()} for r in source]
        return reply(result)
    d=request.data
    if not isinstance(d,dict) or d.get("kind") not in ("handover","incident") or any(
        type(d.get(k)) is not int or not 0<d[k]<2**63 for k in ("site","contract","source")):
        raise ValidationError({"detail":"Choose site, contract and eligible source."})
    reference=d.get("approval_reference")
    if not isinstance(reference,str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{5,79}",reference):
        raise ValidationError({"approval_reference":"Use an opaque verified external approval reference."})
    expiry=day(d.get("expires_on"),"expires_on")
    if not today<expiry<=today+timedelta(days=30):
        raise ValidationError({"expires_on":"Choose an exclusive expiry within 1–30 days."})
    with transaction.atomic():
        site=scope.select_for_update(of=("self",)).filter(pk=d["site"]).first()
        if site is None:return reply({"detail":"Site not found."},404)
        contract=contract_for(site,today).select_for_update(of=("self",)).filter(pk=d["contract"]).first()
        source=_source_qs(site,d["kind"]).select_for_update(of=("self",)).filter(pk=d["source"]).first()
        if contract is None or source is None:return reply({"detail":"Current contract or source not available."},409)
        service_day=_service_day(source,d["kind"])
        if not contract.starts_on<=service_day<=contract.ends_on or expiry>contract.ends_on+timedelta(days=1):
            return reply({"detail":"Release must remain within the signed contract period."},409)
        if d["kind"]=="handover" and user.pk in (source.initiated_by_id,source.receiver_id):
            return reply({"detail":"A handover participant cannot propose client release."},403)
        existing=ClientServiceRelease.objects.filter(**{d["kind"]:source},state__in=["pending","approved"]).first()
        if existing:
            return reply({"detail":"A release is already pending or approved. Revoke it before replacing."},409)
        try:
            with transaction.atomic():
                item=ClientServiceRelease.objects.create(site=site,contract=contract,**{d["kind"]:source},
                    source_revision=source.updated_at,source_state=source.status,service_day=service_day,
                    approval_reference=reference,expires_on=expiry,requested_by=user)
        except IntegrityError:return reply({"detail":"Release already exists."},409)
        _audit(item,user,"client_release_proposed")
        return reply(_staff_row(item,user),201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def decide(request,release_id):
    user=request.user;d=request.data
    if not enabled(user):raise PermissionDenied("Client sharing is disabled.")
    if not isinstance(d,dict) or d.get("action") not in ("approve","reject","revoke"):
        raise ValidationError({"action":"Choose approve, reject or revoke."})
    note=text_field(d.get("note"),"note",10,700)
    with transaction.atomic():
        item=ClientServiceRelease.objects.select_for_update(of=("self",)).select_related("site","requested_by").filter(
            pk=release_id,site_id__in=manager_sites(user).values("pk")).first()
        if item is None:return reply({"detail":"Release not found."},404)
        if d["action"]=="revoke":
            if item.state!="approved":return reply({"detail":"Release is not approved."},409)
            item.state="revoked";item.revoked_by=user;item.revoked_at=timezone.now()
            item.save(update_fields=["state","revoked_by","revoked_at"])
        else:
            if item.state!="pending":return reply({"detail":"Release already decided."},409)
            if user.pk==item.requested_by_id or item.site.organisation_id not in corporate_orgs(user,HQ):
                return reply({"detail":"Independent head-office review required."},403)
            if item.handover_id and user.pk in (item.handover.initiated_by_id,item.handover.receiver_id):
                return reply({"detail":"A handover participant cannot authorize client release."},403)
            if d["action"]=="approve" and (not manager_sites(item.requested_by).filter(pk=item.site_id).exists() or not _valid(item,timezone.localdate(timezone=GHANA))):
                return reply({"detail":"Contract, source, expiry or authorization changed. Reject and prepare again."},409)
            item.state="approved" if d["action"]=="approve" else "rejected"
            item.reviewed_by=user;item.reviewed_at=timezone.now();item.review_note=note
            item.save(update_fields=["state","reviewed_by","reviewed_at","review_note"])
        _audit(item,user,"client_release_decided",note)
        return reply(_staff_row(item,user))


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def client_portal(request):
    user=request.user
    if not enabled(user):return reply({"enabled":False,"results":[],"notice":"Client service sharing is currently disabled."})
    sites=client_sites(user)
    raw=request.query_params.get("organisation")
    if raw is not None:sites=sites.filter(organisation_id=positive(raw,"organisation"))
    today=timezone.localdate(timezone=GHANA)
    # Apply every current source/contract/scope gate in SQL before pagination.
    rows=ClientServiceRelease.objects.filter(site_id__in=sites.values("pk"),state="approved",
        reviewed_by__isnull=False,reviewed_at__isnull=False,expires_on__gt=today,
        contract__status="active",contract__signed_on__isnull=False,contract__signed_on__lte=today,
        contract__starts_on__lte=today,contract__ends_on__gte=today,
        contract__organisation_id=F("site__organisation_id"),contract__branch_id=F("site__branch_id"),
        contract__client_id=F("site__client_id")
    ).filter(contract__starts_on__lte=F("service_day"),contract__ends_on__gte=F("service_day")
    ).exclude(reviewed_by_id=F("requested_by_id")).filter(
        Q(handover__isnull=False,handover__status="approved",handover__updated_at=F("source_revision"),
          handover__site_id=F("site_id"),handover__organisation_id=F("site__organisation_id"),handover__branch_id=F("site__branch_id"),
          handover__reviewed_at__isnull=False,handover__received_at__isnull=False,
          handover__outgoing__shift__ends_at__lte=timezone.now(),handover__incoming__shift__ends_at__lte=timezone.now())
        |Q(incident__isnull=False,incident__status__in=["resolved","closed"],incident__status=F("source_state"),
          incident__updated_at=F("source_revision"),incident__site_id=F("site_id"),
          incident__organisation_id=F("site__organisation_id"),incident__branch_id=F("site__branch_id"))
    ).select_related("site","contract","handover","incident")
    page=positive(request.query_params.get("page","1"),"page",100000)
    # Extra fail-closed check catches imported malformed relations and a source
    # change during query processing. Do not expose counts of withheld rows.
    selected=[_client_row(r) for r in rows.order_by("-service_day","-pk")[(page-1)*25:page*25] if _valid(r,today)]
    return reply({"enabled":True,"results":selected,"page":page,"has_next":rows[(page*25):(page*25+1)].exists(),
        "notice":"Only specifically approved internal status summaries are shown. No physical-presence, contractual compliance or evidence certification."})
