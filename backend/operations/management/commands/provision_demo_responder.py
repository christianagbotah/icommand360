"""Provision the opt-in fictional responder persona for isolated demo testing.

This command NEVER creates or edits a Cedar Integrated Security production identity.
"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from operations.demo_auth import DEMO_ORG_SLUG
from operations.models import AccessGrant, Branch, Employee, Organisation


class Command(BaseCommand):
    help = "Add demo.supervisor to an existing fictional iCommand360 demo tenant (explicit --apply)."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        if not options["apply"]:
            self.stdout.write("Dry run. Use --apply to provision demo.supervisor in the demo tenant only.")
            return
        with transaction.atomic():
            org = Organisation.objects.filter(slug=DEMO_ORG_SLUG).first()
            if org is None:
                raise CommandError("Isolated demo tenant not found; no changes made.")
            branch = Branch.objects.filter(organisation=org, code="ACC").first()
            if branch is None:
                raise CommandError("Demo ACC branch not found.")
            person = Employee.objects.select_for_update().filter(
                organisation=org, branch=branch,
                role=Employee.Role.SUPERVISOR, status=Employee.Status.ACTIVE
            ).order_by("pk").first()
            if person is None:
                raise CommandError("Active fictional ACC supervisor record not found.")
            existing = get_user_model().objects.filter(username="demo.supervisor").first()
            if existing and (existing.is_superuser or existing.is_staff or
                             not existing.is_active or (person.user_id not in (None, existing.pk))):
                raise CommandError("Existing account or employee linkage unsuitable; no changes made.")
            if existing and AccessGrant.objects.filter(user=existing).exclude(
                organisation=org, branch=branch, role=AccessGrant.Role.SUPERVISOR,
                region__isnull=True, client__isnull=True, site__isnull=True,
            ).exists():
                raise CommandError("Existing account has non-demo permissions; no changes made.")
            if person.user_id and (existing is None or person.user_id != existing.pk):
                raise CommandError("Supervisor already belongs to another login.")
            if existing is None:
                existing = get_user_model().objects.create_user(
                    username="demo.supervisor", password=None,
                    is_staff=False, is_superuser=False,
                )
                existing.set_unusable_password()
                existing.save(update_fields=["password"])
            other_employee = Employee.objects.filter(
                user=existing
            ).exclude(pk=person.pk).exists()
            if other_employee:
                raise CommandError("User linked to a different employee; no changes made.")
            AccessGrant.objects.get_or_create(
                user=existing, organisation=org, branch=branch,
                role=AccessGrant.Role.SUPERVISOR,
                region=None, site=None, client=None,
            )
            if person.user_id != existing.pk:
                person.user = existing
                person.save(update_fields=["user", "updated_at"])
            self.stdout.write(self.style.SUCCESS(
                f"Verified demo.supervisor scoped to demo tenant {org.pk}, ACC branch {branch.pk}; "
                f"fictional supervisor employee {person.pk}. No usable password issued."
            ))
