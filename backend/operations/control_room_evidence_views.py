"""Branch-isolated control-room evidence intake, second-person review and download.

No public media links, file mutation, external CCTV fetch or emergency dispatch.
"""
from django.db import transaction
from django.conf import settings
from pathlib import Path
from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .branch_access import management_scopes, corporate_orgs
from .control_room_evidence_scan import scan_stream
from .control_room_evidence_storage import (
    remove_staged_evidence, store_evidence, verified_open,
)
from .models import AuditEvent, ControlRoomCase, IncidentEvidence

ROLES={"admin", "executive", "operations", "supervisor"}
LIMIT_PER_CASE=40


def _can_manage(user, case):
    orgs, branches=management_scopes(user,ROLES)
    return (case.incident.branch_id is not None and
            (case.incident.organisation_id in orgs
             or case.incident.branch_id in branches))


def _case(user, case_id):
    case=get_object_or_404(ControlRoomCase.objects.select_related(
        "incident", "incident__site", "incident__branch"
    ),pk=case_id)
    if not _can_manage(user,case):
        return None
    return case


def _serial(item, *, include_private_custody=False):
    case=item.case
    return {
        "id":item.pk, "case_id":case.pk,
        "incident_reference":case.incident.reference,
        "kind":item.kind,"title":item.title,"description":item.description,
        "source_camera":item.source_camera,
        "source_reference":item.source_reference,
        "recorded_at":item.recorded_at.isoformat() if item.recorded_at else None,
        "original_filename":item.original_filename,
        "content_type":item.mime_type,
        "byte_size":item.byte_size,
        "sha256":item.sha256 if item.storage_key else None,
        "has_attachment":bool(item.storage_key),
        "scan_status":item.scan_status,
        "scan_checked_at":item.scan_checked_at.isoformat() if item.scan_checked_at else None,
        "legal_hold":item.legal_hold,
        "legal_hold_at":item.legal_hold_at.isoformat() if item.legal_hold_at else None,
        "legal_hold_by":item.legal_hold_by.get_username() if item.legal_hold_by_id else None,
        "legal_hold_reason":item.legal_hold_reason if item.legal_hold and include_private_custody else "",
        "retention_review_on":item.retention_review_on.isoformat() if item.retention_review_on else None,
        "retention_last_reviewed_at":item.retention_last_reviewed_at.isoformat()
            if item.retention_last_reviewed_at else None,
        "retention_last_reviewed_by":item.retention_last_reviewed_by.get_username()
            if item.retention_last_reviewed_by_id else None,
        "retention_last_review_note":item.retention_last_review_note if include_private_custody else "",
        "submitted_by":item.submitted_by.get_username(),
        "submitted_at":item.submitted_at.isoformat(),
        "status":item.status,
        "reviewed_by":item.reviewed_by.get_username() if item.reviewed_by_id else None,
        "reviewed_at":item.reviewed_at.isoformat() if item.reviewed_at else None,
        "review_note":item.review_note,
    }


def _plain_text(value, label, low, high):
    if not isinstance(value,str) or not low <= len(value.strip()) <= high:
        raise ValidationError({label:f"Provide {low}–{high} characters."})
    return value.strip()


def _audit(user, item, action, extra=None):
    AuditEvent.objects.create(
        actor=user,organisation_id=item.case.incident.organisation_id,
        action=action, resource="IncidentEvidence",resource_id=str(item.pk),
        changes={
            "case_id":item.case_id,
            "incident_reference":item.case.incident.reference,
            "branch_id":item.case.incident.branch_id,
            "kind":item.kind,
            "sha256":item.sha256 if item.storage_key else None,
            **(extra or {}),
        },
    )


@api_view(["GET","POST"])
@permission_classes([IsAuthenticated])
@parser_classes([JSONParser,MultiPartParser,FormParser])
def case_evidence(request,case_id):
    case=_case(request.user,case_id)
    if case is None:
        return Response({"detail":"Control-room case not found."},status=404)
    if request.method=="GET":
        items=IncidentEvidence.objects.filter(case=case).select_related(
            "case","case__incident","submitted_by","reviewed_by",
            "retention_last_reviewed_by","legal_hold_by",
        ).order_by("-submitted_at","-pk")[:100]
        can_read_private_custody = case.incident.organisation_id in corporate_orgs(
            request.user, {"admin","executive"}
        )
        return Response({
            "results":[_serial(item,include_private_custody=can_read_private_custody)
                       for item in items],
            "limit":100,
            "notice":"Private evidence is accessible only through authorized requests. No CCTV recorder connection is made.",
        })
    # Refuse oversized request bodies BEFORE invoking DRF's multipart parser.
    # Leave room for the form's small textual fields and multipart boundaries.
    content_length=request.META.get("CONTENT_LENGTH","")
    if content_length and content_length.isdecimal():
        if int(content_length) > settings.IC_EVIDENCE_FILE_MAX_BYTES + 1024*1024:
            return Response({"detail":"Evidence request exceeds the 9 MB intake limit."},status=413)
    if not hasattr(request.data,"get"):
        raise ValidationError({"detail":"Provide a supported evidence record."})
    kind=request.data.get("kind")
    if kind not in IncidentEvidence.Kind.values:
        raise ValidationError({"kind":"Choose photo, document or cctv_reference."})
    title=_plain_text(request.data.get("title"),"title",3,160)
    description=_plain_text(request.data.get("description"),"description",10,2000)
    attachment=request.FILES.get("file")
    if kind==IncidentEvidence.Kind.CCTV_REFERENCE:
        if attachment:
            raise ValidationError({"file":"CCTV references are metadata only; upload a PDF/photo record separately."})
        camera=_plain_text(request.data.get("source_camera"),"source_camera",2,130)
        reference=_plain_text(request.data.get("source_reference"),"source_reference",3,300)
        if "://" in reference or "\n" in reference or "\r" in reference:
            raise ValidationError({"source_reference":"Enter a recorder or clip identifier, not a URL or credential."})
        raw_recorded=request.data.get("recorded_at")
        recorded_at=parse_datetime(raw_recorded) if isinstance(raw_recorded,str) else None
        if recorded_at is None or timezone.is_naive(recorded_at):
            raise ValidationError({"recorded_at":"Provide an ISO-8601 date/time with timezone."})
        if recorded_at > timezone.now() + timezone.timedelta(minutes=5):
            raise ValidationError({"recorded_at":"Recording time cannot be in the future."})
    else:
        if not attachment:
            raise ValidationError({"file":"Select a JPEG, PNG, WebP or PDF attachment."})
        if request.data.get("source_camera") or request.data.get("source_reference"):
            raise ValidationError({"source_reference":"Camera references must be entered as a separate CCTV record."})
        camera=reference=""
        recorded_at=None
    # Corporate evidence acceptance is a separate explicit release gate.
    # Scanner readiness does not replace independent offsite preservation,
    # encryption-key escrow and legal/data protection sign-off.
    if attachment is not None and case.incident.organisation.slug != "icommand360-demo":
        if not settings.IC_EVIDENCE_ALLOW_REAL_CLIENT_UPLOADS:
            return Response({
                "detail":"Real-client file intake is paused pending approved offsite evidence preservation and recovery controls. CCTV reference metadata remains available."
            },status=503)
        if not settings.IC_EVIDENCE_CLAMD_SOCKET:
            return Response({
                "detail":"Malware scanner is not configured. File intake remains disabled."
            },status=503)
    staged_key=None
    try:
        with transaction.atomic():
            # Serialize intake per case, including the bounded per-case evidence count.
            locked=ControlRoomCase.objects.select_for_update().get(pk=case.pk)
            if IncidentEvidence.objects.filter(case=locked).count() >= LIMIT_PER_CASE:
                return Response({
                    "detail":"This case has reached the 40-record evidence limit. Contact a supervisor."
                },status=409)
            props={}
            scan_status=IncidentEvidence.ScanStatus.NOT_APPLICABLE
            scan_engine=""
            scan_at=None
            if attachment is not None:
                props=store_evidence(attachment,locked,kind)
                staged_key=props["storage_key"]
                # Scan the entire staged file before exposing it to any download
                # or positive review endpoint; failure is always quarantined.
                with (Path(settings.IC_EVIDENCE_ROOT)/staged_key).open("rb") as source:
                    scan_status,scan_engine=scan_stream(source)
                if scan_engine:
                    scan_at=timezone.now()
            item=IncidentEvidence(
                case=locked,kind=kind,title=title,description=description,
                source_camera=camera,source_reference=reference,
                recorded_at=recorded_at,submitted_by=request.user,
                scan_status=scan_status,scan_engine=scan_engine,
                scan_checked_at=scan_at,
                **props,
            )
            try:
                item.full_clean()
            except DjangoValidationError as error:
                raise ValidationError({"evidence": error.messages})
            item.save()
            _audit(request.user,item,"control_room_evidence_submitted",{
                "title":title,"size":item.byte_size,
                "submitted_at":item.submitted_at.isoformat(),
                "review_status":item.status,
                "malware_scan_status":item.scan_status,
            })
    except Exception:
        if staged_key:
            remove_staged_evidence(staged_key)
        raise
    return Response({"ok":True,"evidence":_serial(item)},status=201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def review_evidence(request,evidence_id):
    if not isinstance(request.data,dict):
        raise ValidationError({"detail":"Provide a verification decision and note."})
    decision=request.data.get("decision")
    if decision not in (IncidentEvidence.Status.VERIFIED,IncidentEvidence.Status.REJECTED):
        raise ValidationError({"decision":"Choose verified or rejected."})
    note=_plain_text(request.data.get("note"),"note",10,1000)
    with transaction.atomic():
        item=get_object_or_404(
            IncidentEvidence.objects.select_for_update(),pk=evidence_id
        )
        if not _can_manage(request.user,item.case):
            return Response({"detail":"Evidence record not found."},status=404)
        if item.status!=IncidentEvidence.Status.PENDING:
            return Response({"detail":"Evidence has already received a final review."},status=409)
        if item.submitted_by_id==request.user.pk:
            return Response({"detail":"Independent review is required; submitters cannot verify their own evidence."},status=403)
        if decision==IncidentEvidence.Status.VERIFIED and item.storage_key:
            if item.scan_status != IncidentEvidence.ScanStatus.CLEAN:
                return Response({
                    "detail":"Unscanned, infected or failed-scan attachments cannot be independently verified."
                },status=409)
            # No positive verification may pass while underlying file integrity fails.
            checked=verified_open(item)
            checked.close()
        item.status=decision
        item.review_note=note
        item.reviewed_by=request.user
        item.reviewed_at=timezone.now()
        try:
            item.full_clean()
        except DjangoValidationError as error:
            raise ValidationError({"evidence": error.messages})
        item.save(update_fields=["status","review_note","reviewed_by","reviewed_at"])
        _audit(request.user,item,"control_room_evidence_reviewed",{
            "decision":decision,"note":note,
            "reviewed_at":item.reviewed_at.isoformat(),
        })
    return Response({"ok":True,"evidence":_serial(item)})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def download_evidence(request,evidence_id):
    item=get_object_or_404(
        IncidentEvidence.objects.select_related("case","case__incident","submitted_by"),
        pk=evidence_id,
    )
    if not _can_manage(request.user,item.case):
        return Response({"detail":"Evidence record not found."},status=404)
    if not item.storage_key:
        return Response({"detail":"This CCTV entry contains a reference, not an uploaded file."},status=404)
    if item.scan_status != IncidentEvidence.ScanStatus.CLEAN:
        return Response({
            "detail":"Attachment is quarantined until the configured malware scanner confirms it is clean.",
            "scan_status":item.scan_status,
        },status=423)
    attachment=verified_open(item)
    _audit(request.user,item,"control_room_evidence_downloaded",{
        "downloaded_at":timezone.now().isoformat(),
    })
    result=FileResponse(
        attachment,as_attachment=True,
        filename=item.original_filename,
        content_type="application/octet-stream",
    )
    result["Cache-Control"]="private, no-store, max-age=0"
    result["Pragma"]="no-cache"
    result["X-Content-Type-Options"]="nosniff"
    result["Content-Security-Policy"]="default-src 'none'; sandbox"
    return result
