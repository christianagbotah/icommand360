"""Explicit initial administrator activation for a verified, empty tenant.

The command does not create accounts or passwords, send mail or enable charges.
The operator must hold and independently verify the external approval record.
"""
import re
from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand,CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from operations.control_room_reporting_views import GHANA
from operations.models import AccessGrant,AuditEvent,Branch,Employee,Organisation
from operations.tenant_plan_views import current_plan


def _empty_tenant(org):
    # Only configuration and plan history may exist before initial access.
    allowed={"Organisation","OrganisationBranding","Region","Branch","TenantPlanProposal","AuditEvent","AccessGrant"}
    for model in apps.get_app_config("operations").get_models():
        if model.__name__ in allowed:continue
        fields={field.name:field for field in model._meta.get_fields() if field.concrete and field.is_relation}
        scope=None
        if "organisation" in fields and fields["organisation"].related_model is Organisation:
            scope=Q(organisation=org)
        if "branch" in fields and fields["branch"].related_model is Branch:
            branch_scope=Q(branch__organisation=org)
            scope=branch_scope if scope is None else scope|branch_scope
        if scope is not None and model._base_manager.filter(scope).exists():
            return False
    return not AuditEvent.objects.filter(organisation=org).exclude(resource__in=(
        "Organisation","OrganisationBranding","Region","Branch","TenantPlanProposal")).exists()


class Command(BaseCommand):
    help="Dry-run or explicitly activate the first corporate admin using an approved plan and two platform authorizers."

    def add_arguments(self,parser):
        parser.add_argument("--organisation",required=True,help="Exact tenant slug")
        parser.add_argument("--user",required=True,help="Existing verified account username")
        parser.add_argument("--operator",required=True,help="Named platform administrator")
        parser.add_argument("--reviewer",required=True,help="Different named platform reviewer")
        parser.add_argument("--approval-reference",required=True,help="Opaque approved change-record reference, not personal information")
        parser.add_argument("--apply",action="store_true")

    @transaction.atomic
    def handle(self,*args,**options):
        reference=options["approval_reference"]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{5,79}",reference):
            raise CommandError("Use an opaque 6–80 character approval reference.")
        org=Organisation.objects.select_for_update().filter(slug=options["organisation"]).first()
        if org is None or org.slug=="icommand360-demo":
            raise CommandError("Eligible non-demo tenant not found.")
        names=[options[k] for k in ("user","operator","reviewer")]
        if len(set(names))!=3:
            raise CommandError("Target, operator and reviewer must be distinct accounts.")
        User=get_user_model()
        users={u.username:u for u in User.objects.select_for_update().filter(username__in=names).order_by("pk")}
        if set(users)!=set(names):
            raise CommandError("Existing named accounts required.")
        target,operator,reviewer=(users[name] for name in names)
        if any(not u.is_active or not u.is_superuser for u in (operator,reviewer)):
            raise CommandError("Two active platform authorizers required.")
        if not target.is_active or target.is_staff or target.is_superuser or target.username.startswith("demo.") or not target.password or not target.has_usable_password():
            raise CommandError("Verified active non-platform account required.")
        if Employee.objects.filter(user=target).exists():
            raise CommandError("An employee account cannot be reused as initial tenant administrator.")
        grants=AccessGrant.objects.filter(user=target)
        replay=AuditEvent.objects.filter(organisation=org,resource="TenantActivation",action="initial_admin_activated",
            changes__target_user_id=target.pk,changes__approval_reference=reference,
            changes__reviewer_id=reviewer.pk,actor=operator).exists()
        if replay and grants.count()==1 and grants.filter(organisation=org,role="admin",
                branch__isnull=True,region__isnull=True,site__isnull=True,client__isnull=True).exists():
            self.stdout.write("Already activated with the same approval; no changes.")
            return
        if grants.exists() or AccessGrant.objects.filter(organisation=org).exists():
            raise CommandError("Initial activation is only for an account without grants and an unassigned tenant.")
        if not _empty_tenant(org):
            raise CommandError("Existing operational records require a separate reviewed access migration.")
        plan=current_plan(org)
        today=timezone.localdate(timezone=GHANA)
        if plan is None or not plan.effective_on<=today<plan.expires_on:
            raise CommandError("An independently approved unexpired tenant plan is required.")
        if not options["apply"]:
            self.stdout.write("DRY_RUN_OK: initial admin assignment eligible; no changes.")
            return
        grant=AccessGrant(user=target,organisation=org,role="admin")
        grant.full_clean();grant.save()
        AuditEvent.objects.create(organisation=org,actor=operator,resource="TenantActivation",resource_id=str(org.pk),
            action="initial_admin_activated",changes={"target_user_id":target.pk,"reviewer_id":reviewer.pk,
                "approval_reference":reference,"plan_id":plan.pk,"grant_id":grant.pk})
        self.stdout.write("INITIAL_ADMIN_ACTIVATED: no accounts, passwords, emails or payments created.")
