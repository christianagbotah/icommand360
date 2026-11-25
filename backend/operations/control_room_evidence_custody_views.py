"""Head-office evidence legal holds and non-destructive retention-review scheduling."""
from datetime import date, timedelta

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .branch_access import corporate_orgs
from .control_room_evidence_views import _serial
from .models import AuditEvent, IncidentEvidence

HOLD_ROLES = {"admin", "executive"}


def _future_review_date(raw):
    if not isinstance(raw,str):
        raise ValidationError({"review_on":"Provide a future review date in YYYY-MM-DD format."})
    try:
        value=date.fromisoformat(raw)
    except ValueError:
        raise ValidationError({"review_on":"Provide a valid YYYY-MM-DD date."})
    today=timezone.localdate()
    if value<=today or value>today+timedelta(days=3650):
        raise ValidationError({"review_on":"Choose a future review date within 10 years."})
    return value


def _note(data):
    note=data.get("note")
    if not isinstance(note,str) or not 10 <= len(note.strip()) <= 1000:
        raise ValidationError({"note":"Document the action with 10–1000 characters."})
    return note.strip()


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def custody_action(request,evidence_id):
    if not isinstance(request.data,dict):
        raise ValidationError({"detail":"Submit a JSON custody action and review note."})
    action=request.data.get("action")
    if action not in ("place_hold","release_hold","set_retention_review","record_retention_review"):
        raise ValidationError({"action":"Choose place_hold, release_hold, set_retention_review or record_retention_review."})
    note=_note(request.data)
    if not request.user.is_active:
        raise PermissionDenied("An active Head Office account is required.")
    with transaction.atomic():
        # PostgreSQL cannot SELECT FOR UPDATE across nullable outer joins.
        # Do not join nullable reviewed_by/legal_hold_by relations here.
        item=get_object_or_404(
            IncidentEvidence.objects.select_for_update().select_related(
                "case","case__incident","submitted_by"
            ),pk=evidence_id
        )
        if item.case.incident.organisation_id not in corporate_orgs(request.user,HOLD_ROLES):
            return Response({"detail":"Evidence record not found."},status=404)
        previous={
            "legal_hold":item.legal_hold,
            "retention_review_on":item.retention_review_on.isoformat()
                if item.retention_review_on else None,
        }
        now=timezone.now()
        changes={
            "action":action,"reason":note,
            "branch_id":item.case.incident.branch_id,
            "case_id":item.case_id,
            "previous":previous,
            "automatic_deletion":False,
        }
        if action=="place_hold":
            if item.legal_hold:
                return Response({"detail":"A legal hold is already active."},status=409)
            item.legal_hold=True
            item.legal_hold_by=request.user
            item.legal_hold_at=now
            item.legal_hold_reason=note
            fields=["legal_hold","legal_hold_by","legal_hold_at","legal_hold_reason"]
        elif action=="release_hold":
            if not item.legal_hold:
                return Response({"detail":"There is no active legal hold to release."},status=409)
            item.legal_hold=False
            fields=["legal_hold"]
        elif action=="record_retention_review":
            if item.retention_review_on is None and not item.legal_hold:
                return Response({"detail":"Schedule a retention review or place a hold first."},status=409)
            if item.submitted_by_id==request.user.pk:
                return Response({"detail":"A separate Head Office reviewer must record the retention review."},status=403)
            if item.retention_last_reviewed_at and timezone.localtime(
                item.retention_last_reviewed_at
            ).date()==timezone.localdate():
                return Response({"detail":"This evidence was already reviewed today."},status=409)
            new_date=_future_review_date(request.data.get("review_on"))
            item.retention_last_reviewed_at=now
            item.retention_last_reviewed_by=request.user
            item.retention_last_review_note=note
            item.retention_review_on=new_date
            fields=[
                "retention_last_reviewed_at","retention_last_reviewed_by",
                "retention_last_review_note","retention_review_on",
            ]
            changes["new_review_on"]=new_date.isoformat()
            changes["reviewed_at"]=now.isoformat()
            changes["preserved_legal_hold"]=item.legal_hold
        else:
            raw=request.data.get("review_on")
            if raw is None:
                review_on=None
            else:
                if not isinstance(raw,str):
                    raise ValidationError({"review_on":"Provide YYYY-MM-DD or null to clear."})
                review_on=_future_review_date(raw)
            if item.retention_review_on==review_on:
                return Response({"detail":"The retention review date has not changed."},status=409)
            item.retention_review_on=review_on
            fields=["retention_review_on"]
            changes["new_review_on"]=review_on.isoformat() if review_on else None
        if action=="record_retention_review":
            try:
                item.full_clean()
            except DjangoValidationError as exc:
                raise ValidationError({"evidence":exc.messages})
        item.save(update_fields=fields)
        AuditEvent.objects.create(
            actor=request.user,
            organisation_id=item.case.incident.organisation_id,
            action="control_room_evidence_custody",
            resource="IncidentEvidence",
            resource_id=str(item.pk),
            changes=changes,
        )
    return Response({"ok":True,"evidence":_serial(item,include_private_custody=True),
                     "notice":"Custody metadata updated. No evidence was deleted or released publicly."})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def retention_review_queue(request):
    """Head-office-only, read-only queue across company branches.

    No attachment bytes, storage keys, camera references, evidence descriptions,
    custody reasons or operator secrets are included. No expiry or deletion.
    """
    from django.db.models import Q
    from rest_framework.exceptions import PermissionDenied
    from .models import Branch

    def positive_id(field, value):
        if (not isinstance(value, str) or not value.isascii()
                or not value.isdecimal() or len(value) > 10 or int(value) <= 0):
            raise ValidationError({field: "Provide a positive numeric identifier."})
        return int(value)

    if not request.user.is_active:
        raise PermissionDenied("An active Head Office account is required.")
    organisation = positive_id("organisation", request.query_params.get("organisation"))
    if organisation not in corporate_orgs(request.user, HOLD_ROLES):
        raise PermissionDenied("Head Office custody authorization required.")
    branch_raw = request.query_params.get("branch")
    branch = positive_id("branch", branch_raw) if branch_raw is not None else None
    if branch is not None and not Branch.objects.filter(
        pk=branch, organisation_id=organisation
    ).exists():
        raise ValidationError({"branch": "Branch does not belong to this company."})
    view = request.query_params.get("view", "due")
    if view not in {"due", "next30", "held", "all"}:
        raise ValidationError({"view": "Choose due, next30, held or all."})
    page = positive_id("page", request.query_params.get("page", "1"))
    if page > 10000:
        raise ValidationError({"page": "Page number is too large."})

    today = timezone.localdate()
    cutoff = today + timedelta(days=30)
    records = IncidentEvidence.objects.filter(
        case__incident__organisation_id=organisation
    )
    if branch is not None:
        records = records.filter(case__incident__branch_id=branch)
    with_dates = records.filter(retention_review_on__isnull=False)
    counts = {
        "due": with_dates.filter(retention_review_on__lte=today).count(),
        "next30": with_dates.filter(
            retention_review_on__gt=today, retention_review_on__lte=cutoff
        ).count(),
        "held": records.filter(legal_hold=True).count(),
        "held_without_date": records.filter(
            legal_hold=True, retention_review_on__isnull=True
        ).count(),
    }
    if view == "due":
        records = with_dates.filter(retention_review_on__lte=today)
    elif view == "next30":
        records = with_dates.filter(
            retention_review_on__gt=today, retention_review_on__lte=cutoff
        )
    elif view == "held":
        records = records.filter(legal_hold=True)
    else:
        records = records.filter(
            Q(retention_review_on__isnull=False) | Q(legal_hold=True)
        )
    total = records.count()
    limit = 50
    start = (page - 1) * limit
    rows = records.select_related(
        "case", "case__incident", "case__incident__branch"
    ).order_by("retention_review_on", "pk")[start:start + limit]

    def project(item):
        due = item.retention_review_on
        days = (due - today).days if due else None
        state = (
            "hold_without_date" if due is None else
            "overdue" if days < 0 else
            "due_today" if days == 0 else
            "upcoming" if days <= 30 else "scheduled"
        )
        return {
            "id": item.pk,
            "case_id": item.case_id,
            "reference": item.case.incident.reference,
            "branch_name": item.case.incident.branch.name,
            "title": item.title,
            "kind": item.kind,
            "review_on": due.isoformat() if due else None,
            "days_until_review": days,
            "state": state,
            "legal_hold": item.legal_hold,
            "review_status": item.status,
            "last_reviewed_at": item.retention_last_reviewed_at.isoformat()
                if item.retention_last_reviewed_at else None,
        }

    response = Response({
        "as_of": today.isoformat(),
        "counts": counts,
        "view": view,
        "page": page,
        "limit": limit,
        "total": total,
        "next_page": page + 1 if start + limit < total else None,
        "results": [project(item) for item in rows],
        "notice": "Internal review scheduling only; no automatic deletion, release or external notification.",
    })
    response["Cache-Control"] = "private, no-store, max-age=0"
    return response
