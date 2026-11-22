"""Patrol routes and officer checkpoint verification, scoped to a company branch.

A checked code proves knowledge of a site-issued tag, NOT physical presence.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from .models import TimeStamped


class PatrolRoute(TimeStamped):
    organisation = models.ForeignKey("operations.Organisation", on_delete=models.PROTECT, related_name="patrol_routes")
    branch = models.ForeignKey("operations.Branch", on_delete=models.PROTECT, related_name="patrol_routes")
    site = models.ForeignKey("operations.Site", on_delete=models.PROTECT, related_name="patrol_routes")
    code = models.CharField(max_length=35)
    name = models.CharField(max_length=160)
    active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    class Meta:
        ordering = ["site__name", "name"]
        constraints = [
            models.UniqueConstraint(fields=["organisation", "code"], name="patrol_route_unique_org_code"),
        ]

    def clean(self):
        if self.site_id and self.branch_id and (
            self.site.organisation_id != self.organisation_id or self.site.branch_id != self.branch_id
        ):
            raise ValidationError("Patrol route must belong to the selected site, company and branch.")


class PatrolCheckpoint(TimeStamped):
    route = models.ForeignKey(PatrolRoute, on_delete=models.PROTECT, related_name="checkpoints")
    sequence = models.PositiveSmallIntegerField()
    name = models.CharField(max_length=120)
    instructions = models.CharField(max_length=300, blank=True)
    code_hash = models.CharField(max_length=140)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["sequence"]
        constraints = [
            models.UniqueConstraint(fields=["route", "sequence"], name="patrol_checkpoint_unique_position"),
        ]


class PatrolRound(TimeStamped):
    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Scheduled"
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"

    route = models.ForeignKey(PatrolRoute, on_delete=models.PROTECT, related_name="rounds")
    officer = models.ForeignKey("operations.Employee", on_delete=models.PROTECT, related_name="patrol_rounds")
    scheduled_start = models.DateTimeField()
    scheduled_end = models.DateTimeField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.SCHEDULED)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_patrol_rounds")

    class Meta:
        ordering = ["-scheduled_start", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["route", "officer", "scheduled_start"], name="patrol_unique_officer_start"),
        ]

    def clean(self):
        if self.route_id and self.officer_id and (
            self.officer.organisation_id != self.route.organisation_id or
            self.officer.branch_id != self.route.branch_id
        ):
            raise ValidationError("The patrol officer must belong to the route's company and branch.")
        if self.scheduled_start and self.scheduled_end and self.scheduled_end <= self.scheduled_start:
            raise ValidationError("Patrol end must follow scheduled start.")


class PatrolVisit(TimeStamped):
    round = models.ForeignKey(PatrolRound, on_delete=models.PROTECT, related_name="visits")
    checkpoint = models.ForeignKey(PatrolCheckpoint, on_delete=models.PROTECT, related_name="visits")
    recorded_at = models.DateTimeField(default=timezone.now)
    officer = models.ForeignKey("operations.Employee", on_delete=models.PROTECT)
    note = models.CharField(max_length=500, blank=True)
    needs_attention = models.BooleanField(default=False)

    class Meta:
        ordering = ["recorded_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["round", "checkpoint"], name="patrol_unique_checkpoint_visit"),
        ]

    def clean(self):
        if self.round_id and self.checkpoint_id and self.checkpoint.route_id != self.round.route_id:
            raise ValidationError("Checkpoint belongs to another patrol route.")
        if self.round_id and self.officer_id and self.officer_id != self.round.officer_id:
            raise ValidationError("Only the assigned officer can record this checkpoint.")
