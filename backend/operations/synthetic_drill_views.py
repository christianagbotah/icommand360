"""Versioned synthetic exercises isolated from all live operations."""
import uuid
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import F,Q
from django.utils import timezone
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import ValidationError,PermissionDenied
from . import models
from .branch_access import management_scopes,corporate_orgs
from .control_room_reporting_views import positive,reply

DEMO="icommand360-demo"
ROLES={"admin","executive","operations","supervisor"}
VERSION=1
NOTICE="Synthetic practice only. No live incidents, alerts, dispatch, attendance or employment records are created. Scores are not professional certification."
SCENARIOS=(
    ("Overdue patrol report","Medium","A fictional patrol has no recorded completion.",
     ("Review the recorded exception and contact the authorized supervisor.","Change payroll immediately.","Close without rationale."),0,
     "Missing timestamps do not establish absence. Record reviewed follow-up."),
    ("Responder declines assignment","High","A fictional responder declines a digital task.",
     ("Mark the declined task accepted.","Review authorized availability, record reassignment and await acceptance.","Treat assignment as proof of arrival."),1,
     "Reassignment requires a documented reason and explicit acceptance."),
    ("Uncertain equipment condition","Medium","A fictional handover contains conflicting equipment reports.",
     ("Erase the outgoing statement.","Transfer custody automatically.","Preserve both reports and arrange independent review."),2,
     "Preserve original declarations and review quarantine needs independently."),
    ("Client asks for incident details","Low","A fictional client requests internal records without approved sharing.",
     ("Confirm contractual access and privacy authorization before sharing.","Send the entire internal history.","Publish internal notes publicly."),0,
     "Only approved information may be shared through authorized channels."),
)


def branches(user,org):
    corporate,allowed=management_scopes(user,ROLES)
    return models.Branch.objects.filter(organisation_id=org,organisation__slug=DEMO,status="active").filter(
        Q(organisation_id__in=corporate)|Q(pk__in=allowed))


def score(answers):
    if (not isinstance(answers,list) or len(answers)!=len(SCENARIOS) or
            any(type(a) is not int or not 0<=a<len(s[3]) for a,s in zip(answers,SCENARIOS))):
        raise ValueError("Choose one valid answer for every exercise.")
    return sum(a==s[4] for a,s in zip(answers,SCENARIOS))


def visible(user,org):
    hq=org in corporate_orgs(user,ROLES)
    qs=models.SyntheticDrillAttempt.objects.filter(organisation_id=org,organisation__slug=DEMO,
        branch__organisation_id=F("organisation_id"),branch_id__in=branches(user,org).values("pk"))
    return qs if hq else qs.filter(participant=user)


def row(item,user,hq):
    try:valid=item.version==VERSION and score(item.answers)==item.score
    except ValueError:valid=False
    return {"id":item.pk,"branch":item.branch.name,"own":item.participant_id==user.pk,
        "score":item.score if valid else None,"maximum":len(SCENARIOS),"version":item.version,
        "submitted_at":item.submitted_at.isoformat(),"review_state":item.review_state if valid else "reconcile",
        "reviewed_at":item.reviewed_at.isoformat() if item.reviewed_at else None,
        "can_review":valid and hq and item.review_state=="pending" and item.participant_id!=user.pk,
        "feedback":[{"title":s[0],"correct":a==s[4],"explanation":s[5]} for a,s in zip(item.answers,SCENARIOS)]
            if valid and item.participant_id==user.pk else []}


@api_view(["GET","POST"])
@permission_classes([IsAuthenticated])
def drills(request):
    if request.method=="GET":
        org=positive(request.query_params.get("organisation"),"organisation")
        available=branches(request.user,org)
        raw=request.query_params.get("branch")
        if raw is not None:available=available.filter(pk=positive(raw,"branch"))
        if not available.exists():
            return reply({"eligible":False,"notice":NOTICE})
        page=positive(request.query_params.get("page","1"),"page",100000)
        qs=visible(request.user,org).filter(branch_id__in=available.values("pk")).select_related("branch")
        return reply({"eligible":True,"notice":NOTICE,"version":VERSION,
            "scenarios":[{"title":s[0],"severity":s[1],"description":s[2],"choices":s[3]} for s in SCENARIOS],
            "branches":list(available.order_by("name","pk").values("id","name")[:100]),"total":qs.count(),
            "results":[row(x,request.user,org in corporate_orgs(request.user,ROLES)) for x in qs.order_by("-submitted_at","-pk")[(page-1)*25:page*25]]})
    d=request.data
    if not isinstance(d,dict) or set(d)!={"organisation","branch","version","answers","submission_id"} or any(
        type(d.get(k)) is not int or not 0<d[k]<2**63 for k in ("organisation","branch","version")):
        raise ValidationError({"detail":"Submit only the synthetic exercise selections."})
    if d["version"]!=VERSION:return reply({"detail":"Exercise version changed. Refresh the training register."},409)
    try:
        value=score(d["answers"]);key=uuid.UUID(str(d.get("submission_id")))
        if key.version!=4 or str(key)!=d["submission_id"]:raise ValueError("Use canonical UUID v4.")
    except (ValueError,TypeError,AttributeError) as exc:raise ValidationError({"detail":str(exc)})
    org=d["organisation"]
    with transaction.atomic():
        company=models.Organisation.objects.select_for_update(no_key=True).filter(pk=org,slug=DEMO).first()
        if company is None:return reply({"detail":"Synthetic training scope not found."},404)
        user=get_user_model().objects.filter(pk=request.user.pk,is_active=True).first()
        if user is None:raise PermissionDenied("Current training authority required.")
        branch=branches(user,org).filter(pk=d["branch"]).first()
        if branch is None:return reply({"detail":"Synthetic training scope not found."},404)
        qs=models.SyntheticDrillAttempt.objects.filter(organisation=company)
        old=qs.filter(participant=user,submission_id=key).first()
        if old:
            if old.branch_id!=branch.pk or old.version!=VERSION or old.answers!=d["answers"]:
                return reply({"detail":"Submission identity already used."},409)
            return reply({**row(old,user,False),"replayed":True})
        if qs.filter(participant=user).count()>=30 or qs.count()>=1000:
            return reply({"detail":"Synthetic training history limit reached; ask an authorized administrator to review retention."},409)
        item=qs.create(organisation=company,branch=branch,participant=user,submission_id=key,version=VERSION,answers=d["answers"],score=value)
        return reply({**row(item,user,False),"replayed":False},201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def review(request,attempt_id):
    d=request.data
    if not isinstance(d,dict) or set(d)!={"organisation","decision"} or type(d.get("organisation")) is not int or not 0<d["organisation"]<2**63 or d.get("decision") not in ("acknowledged","repeat_recommended"):
        raise ValidationError({"detail":"Choose a synthetic review decision."})
    org=d["organisation"]
    with transaction.atomic():
        company=models.Organisation.objects.select_for_update(no_key=True).filter(pk=org,slug=DEMO).first()
        if company is None:return reply({"detail":"Synthetic training scope not found."},404)
        user=get_user_model().objects.filter(pk=request.user.pk,is_active=True).first()
        if user is None or org not in corporate_orgs(user,ROLES):raise PermissionDenied("Independent demo HQ reviewer required.")
        item=visible(user,org).select_for_update(of=("self",)).select_related("branch").filter(pk=attempt_id).first()
        if item is None:return reply({"detail":"Training attempt not found."},404)
        if item.participant_id==user.pk:raise PermissionDenied("A different reviewer is required.")
        if item.review_state!="pending":
            if item.reviewed_by_id==user.pk and item.review_state==d["decision"]:return reply({**row(item,user,True),"replayed":True})
            return reply({"detail":"Training attempt already reviewed."},409)
        participant=get_user_model().objects.filter(pk=item.participant_id,is_active=True).first()
        if participant is None or not branches(participant,org).filter(pk=item.branch_id).exists():
            return reply({"detail":"Participant scope changed; reconcile training history."},409)
        try:valid=item.version==VERSION and score(item.answers)==item.score
        except ValueError:valid=False
        if not valid:return reply({"detail":"Training history requires reconciliation."},409)
        item.review_state=d["decision"];item.reviewed_by=user;item.reviewed_at=timezone.now()
        item.save(update_fields=["review_state","reviewed_by","reviewed_at"])
        return reply({**row(item,user,True),"replayed":False})
