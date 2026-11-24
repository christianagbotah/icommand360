"""Head-office evidence legal holds and non-destructive retention-review scheduling."""
from datetime import date, timedelta

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .branch_access import corporate_orgs
from .control_room_evidence_views import _serial
from .models import AuditEvent, IncidentEvidence

HOLD_ROLES = {"admin", "executive"}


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
    if action not in ("place_hold","release_hold","set_retention_review"):
        raise ValidationError({"action":"Choose place_hold, release_hold, or set_retention_review."})
    note=_note(request.data)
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
        else:
            raw=request.data.get("review_on")
            if raw is None:
                review_on=None
            else:
                if not isinstance(raw,str):
                    raise ValidationError({"review_on":"Provide YYYY-MM-DD or null to clear."})
                try:
                    review_on=date.fromisoformat(raw)
                except ValueError:
                    raise ValidationError({"review_on":"Provide a valid YYYY-MM-DD."})
                if review_on <= now.date() or review_on > now.date()+timedelta(days=3650):
                    raise ValidationError({"review_on":"Choose a future review date within 10 years."})
            if item.retention_review_on==review_on:
                return Response({"detail":"The retention review date has not changed."},status=409)
            item.retention_review_on=review_on
            fields=["retention_review_on"]
            changes["new_review_on"]=review_on.isoformat() if review_on else None
        item.save(update_fields=fields)
        AuditEvent.objects.create(
            actor=request.user,
            organisation_id=item.case.incident.organisation_id,
            action="control_room_evidence_custody",
            resource="IncidentEvidence",
            resource_id=str(item.pk),
            changes=changes,
        )
    return Response({"ok":True,"evidence":_serial(item),
                     "notice":"Custody metadata updated. No evidence was deleted or released publicly."})
