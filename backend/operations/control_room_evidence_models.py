"""Scoped, append-only incident evidence and independent review metadata.

Files are stored privately, outside publicly served URLs, by the evidence service.
No file contents, public storage paths, or secrets are exposed by model serializers.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class IncidentEvidence(models.Model):
    class Kind(models.TextChoices):
        PHOTO = "photo", "Photograph"
        DOCUMENT = "document", "Document (PDF)"
        CCTV_REFERENCE = "cctv_reference", "CCTV footage reference"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending verification"
        VERIFIED = "verified", "Verified by second person"
        REJECTED = "rejected", "Rejected by second person"

    class ScanStatus(models.TextChoices):
        NOT_APPLICABLE = "not_applicable", "CCTV reference; no file"
        UNSCANNED = "unscanned", "Not yet scanned"
        CLEAN = "clean", "Scanner reported clean"
        INFECTED = "infected", "Scanner reported malicious content"
        ERROR = "error", "Scan failed; quarantined"

    case = models.ForeignKey(
        "operations.ControlRoomCase", on_delete=models.PROTECT,
        related_name="evidence_records",
    )
    kind = models.CharField(max_length=24, choices=Kind.choices)
    title = models.CharField(max_length=160)
    description = models.TextField()
    source_camera = models.CharField(max_length=130, blank=True)
    source_reference = models.CharField(max_length=300, blank=True)
    recorded_at = models.DateTimeField(null=True, blank=True)
    original_filename = models.CharField(max_length=160, blank=True)
    storage_key = models.CharField(max_length=150, blank=True, unique=True, null=True)
    mime_type = models.CharField(max_length=80, blank=True)
    byte_size = models.PositiveIntegerField(default=0)
    sha256 = models.CharField(max_length=64, blank=True)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="submitted_incident_evidence",
    )
    submitted_at = models.DateTimeField(default=timezone.now, db_index=True)
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.PENDING)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name="reviewed_incident_evidence",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=1000, blank=True)
    scan_status = models.CharField(
        max_length=20, choices=ScanStatus.choices, default=ScanStatus.UNSCANNED
    )
    scan_checked_at = models.DateTimeField(null=True, blank=True)
    scan_engine = models.CharField(max_length=80, blank=True)
    legal_hold = models.BooleanField(default=False)
    legal_hold_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name="incident_evidence_holds",
    )
    legal_hold_at = models.DateTimeField(null=True, blank=True)
    legal_hold_reason = models.CharField(max_length=1000, blank=True)
    retention_review_on = models.DateField(null=True, blank=True)
    retention_last_reviewed_at = models.DateTimeField(null=True, blank=True)
    retention_last_reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name="completed_incident_evidence_retention_reviews",
    )
    retention_last_review_note = models.CharField(max_length=1000, blank=True)

    class Meta:
        ordering = ("-submitted_at", "-pk")
        indexes = [models.Index(fields=("case", "submitted_at"), name="cr_evidence_case_date")]

    def clean(self):
        if self.case_id and (
            not self.case.incident.branch_id
            or self.case.incident.site.branch_id != self.case.incident.branch_id
        ):
            raise ValidationError("Evidence requires a branch-linked incident and site.")
        if self.kind == self.Kind.CCTV_REFERENCE:
            if (self.storage_key or self.original_filename or self.byte_size or self.sha256
                or not self.source_camera.strip() or not self.source_reference.strip()
                or self.recorded_at is None):
                raise ValidationError(
                    "A CCTV reference requires a camera, timestamp and recorder reference, not an uploaded file."
                )
        elif self.kind in (self.Kind.PHOTO, self.Kind.DOCUMENT):
            if (not self.storage_key or not self.original_filename or not self.sha256
                or self.byte_size <= 0 or not self.mime_type):
                raise ValidationError("File evidence requires a stored attachment and checksum.")
            if self.kind == self.Kind.DOCUMENT and self.mime_type != "application/pdf":
                raise ValidationError("Document evidence must be a PDF.")
            if self.kind == self.Kind.PHOTO and not self.mime_type.startswith("image/"):
                raise ValidationError("Photo evidence must be an accepted image format.")
        if self.legal_hold and (
            not self.legal_hold_by_id or not self.legal_hold_at
            or len(self.legal_hold_reason.strip()) < 10
        ):
            raise ValidationError("A legal hold requires an authorized owner, time and reason.")
        if (self.retention_last_reviewed_at is not None
            or self.retention_last_reviewed_by_id is not None
            or self.retention_last_review_note):
            if (self.retention_last_reviewed_at is None
                or self.retention_last_reviewed_by_id is None
                or len(self.retention_last_review_note.strip()) < 10):
                raise ValidationError("A manual custody review needs an authorized reviewer, timestamp and reason.")
        if self.status != self.Status.PENDING and (
            not self.reviewed_by_id or not self.reviewed_at or len(self.review_note.strip()) < 10
        ):
            raise ValidationError("A verification decision requires a second reviewer and recorded reason.")
