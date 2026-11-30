"""CI-only upgrade rehearsal on a disposable PostgreSQL service; never production."""
import os
from datetime import timedelta
from pathlib import Path
from django.conf import settings
from django.core.management.base import BaseCommand,CommandError
from django.db import connection,transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.recorder import MigrationRecorder
from django.utils import timezone
from operations.runtime_upgrade_plan import BASELINE,CHAIN,TARGET,approved_suffix,verify_pinned_files
from .apply_runtime_upgrade import apply_reviewed_suffix
from .plan_runtime_upgrade import reviewed_digest


class Command(BaseCommand):
    help="Rehearse the pinned additive 0032-to-current migration chain on an EMPTY synthetic CI database."

    def handle(self,*args,**options):
        db=connection.settings_dict
        if (os.environ.get("GITHUB_ACTIONS")!="true" or os.environ.get("DJANGO_TESTING")!="1"
                or connection.vendor!="postgresql" or db["HOST"]!="127.0.0.1"
                or str(db["PORT"])!="55432" or db["NAME"]!="icommand_ci"
                or db["USER"]!="icommand_ci" or settings.IC_EVIDENCE_ALLOW_REAL_CLIENT_UPLOADS):
            raise CommandError("Only the disposable GitHub CI PostgreSQL service is permitted.")
        if connection.introspection.table_names():
            raise CommandError("Rehearsal requires an empty database; no existing tables may be changed.")
        try:
            verify_pinned_files(Path(__file__).resolve().parents[2]/"migrations")
        except (OSError,ValueError) as exc:
            raise CommandError(str(exc)) from exc

        executor=MigrationExecutor(connection)
        leaves=executor.loader.graph.leaf_nodes()
        baseline_targets=[node for node in leaves if node[0]!="operations"]+[BASELINE]
        # No backwards migration or dropping existing data: the database is empty.
        if any(backwards for _,backwards in executor.migration_plan(baseline_targets)):
            raise CommandError("Unexpected baseline rollback.")
        executor.migrate(baseline_targets)
        old_apps=executor.loader.project_state(baseline_targets).apps
        model=lambda name:old_apps.get_model("operations",name)
        User=old_apps.get_model("auth","User")
        actor=User.objects.create(username="synthetic-upgrade-outgoing")
        receiver=User.objects.create(username="synthetic-upgrade-incoming")
        manager=User.objects.create(username="synthetic-upgrade-manager")
        org=model("Organisation").objects.create(name="Synthetic upgrade rehearsal",slug="synthetic-upgrade")
        branch=model("Branch").objects.create(organisation=org,name="Synthetic branch",code="UPG")
        region=model("Region").objects.create(organisation=org,name="Synthetic region",code="UPG")
        client=model("Client").objects.create(organisation=org,branch=branch,name="Synthetic client")
        site=model("Site").objects.create(organisation=org,branch=branch,region=region,client=client,code="UPG",name="Synthetic gate")
        outgoing=model("Employee").objects.create(organisation=org,branch=branch,user=actor,
            employee_number="UPG-O",first_name="Synthetic",last_name="Outgoing",role="guard")
        incoming=model("Employee").objects.create(organisation=org,branch=branch,user=receiver,
            employee_number="UPG-I",first_name="Synthetic",last_name="Incoming",role="guard")
        now=timezone.now()
        shift1=model("Shift").objects.create(organisation=org,branch=branch,site=site,starts_at=now-timedelta(hours=9),ends_at=now-timedelta(hours=1))
        shift2=model("Shift").objects.create(organisation=org,branch=branch,site=site,starts_at=now-timedelta(hours=1),ends_at=now+timedelta(hours=7))
        assignment1=model("ShiftAssignment").objects.create(shift=shift1,employee=outgoing)
        assignment2=model("ShiftAssignment").objects.create(shift=shift2,employee=incoming)
        common=dict(organisation=org,branch=branch,site=site,outgoing=assignment1,incoming=assignment2,initiated_by=actor)
        retry_shift1=model("Shift").objects.create(organisation=org,branch=branch,site=site,starts_at=shift1.starts_at-timedelta(days=1),ends_at=shift1.ends_at-timedelta(days=1))
        retry_shift2=model("Shift").objects.create(organisation=org,branch=branch,site=site,starts_at=shift2.starts_at-timedelta(days=1),ends_at=shift2.ends_at-timedelta(days=1))
        retry_out=model("ShiftAssignment").objects.create(shift=retry_shift1,employee=outgoing)
        retry_in=model("ShiftAssignment").objects.create(shift=retry_shift2,employee=incoming)
        old=model("ShiftHandover")
        original=old.objects.create(**common,outgoing_summary="Synthetic legacy approved handover.",
            status="approved",receiver=receiver,reviewed_by=manager,received_at=now,reviewed_at=now)
        pk=original.pk
        executor=MigrationExecutor(connection)
        plan=executor.migration_plan(executor.loader.graph.leaf_nodes())
        remaining=approved_suffix(MigrationRecorder(connection).applied_migrations(),
            executor.loader.graph.leaf_nodes("operations"),
            [(m.app_label,m.name,backwards) for m,backwards in plan])
        if remaining!=CHAIN:raise CommandError("Expected entire additive chain from 0032.")
        # Apply all exactly reviewed forward migrations in a disposable rehearsal.
        with transaction.atomic(durable=True):
            if apply_reviewed_suffix(reviewed_digest(remaining))!=len(CHAIN):
                raise CommandError("Atomic rehearsal did not apply the exact chain.")
        executor=MigrationExecutor(connection)
        new_apps=executor.loader.project_state().apps
        new=new_apps.get_model("operations","ShiftHandover")
        if new.objects.get(pk=pk).followup_policy_source!="legacy_default":
            raise CommandError("Existing handover lost its legacy policy default.")
        if new.objects.get(pk=pk).outgoing_summary!=original.outgoing_summary:
            raise CommandError("Existing handover content changed.")
        # Old model has no newly added fields. This is a real old-schema INSERT
        # against the upgraded PostgreSQL schema, not a backward migration.
        legacy=old.objects.create(**{**common,"outgoing":retry_out,"incoming":retry_in},outgoing_summary="Synthetic previous-runtime write after upgrade.")
        row=new.objects.get(pk=legacy.pk)
        if row.followup_policy_source!="legacy_default" or row.client_submission_id is not None:
            raise CommandError("Previous-runtime INSERT compatibility failed.")
        old.objects.filter(pk=legacy.pk).update(receiver_note="Synthetic old-runtime update.")
        if new.objects.get(pk=legacy.pk).receiver_note!="Synthetic old-runtime update.":
            raise CommandError("Previous-runtime UPDATE compatibility failed.")
        executor=MigrationExecutor(connection)
        remaining=approved_suffix(MigrationRecorder(connection).applied_migrations(),
            executor.loader.graph.leaf_nodes("operations"),
            [(m.app_label,m.name,backwards) for m,backwards in executor.migration_plan(executor.loader.graph.leaf_nodes())])
        if remaining:raise CommandError("Unexpected pending migration after rehearsal.")
        self.stdout.write(self.style.SUCCESS(
            f"UPGRADE_REHEARSAL_OK baseline={BASELINE[1]} target={TARGET[1]} migrations={len(CHAIN)} old_insert=ok old_update=ok"))
