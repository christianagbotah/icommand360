"""Read-only integrated migration preflight and shared exact-plan inspection."""
from pathlib import Path
import json
import os
import re
from django.conf import settings
from django.core.management.base import BaseCommand,CommandError
from django.db import connection,transaction,migrations
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.recorder import MigrationRecorder
from operations.runtime_upgrade_plan import BASELINE,BASELINE_BLOB,CHAIN,PINS,TARGET,approved_suffix,verify_pinned_files
from operations.runtime_upgrade_digest import digest_plan

ROOT=Path("/home/lightworld/webapps/cedar-command360")
EVIDENCE_ROOT=ROOT/"backend/private-evidence"


def checked_release(require_protected=False):
    if connection.vendor!="postgresql":
        raise CommandError("PostgreSQL required for migration preflight.")
    if settings.DEBUG or os.environ.get("DJANGO_TESTING")=="1":
        raise CommandError("Use the separate synthetic rehearsal command for testing.")
    if settings.IC_EVIDENCE_ROOT!=EVIDENCE_ROOT.resolve() or any((
        settings.IC_EVIDENCE_ALLOW_REAL_CLIENT_UPLOADS,
        settings.IC_CLIENT_SERVICE_RELEASE_ENABLED,
        settings.IC_POST_PROOF_ENABLED,
        settings.IC_LOCAL_LOCATION_PREVIEW_ENABLED,
        settings.IC_TENANT_PROVISIONING_LIMITS_ENABLED,
    )):
        raise CommandError("Evidence path or safety flags do not match the reviewed deployment policy.")
    release=Path(__file__).resolve().parents[4]
    parent=release.parent
    protected=(parent.parent==Path("/var/tmp") and
        bool(re.fullmatch(r"icommand360-chain\.[A-Za-z0-9]{8}",parent.name)) and
        all(path.stat().st_uid==0 and not path.stat().st_mode&0o022 for path in (parent,release)))
    if not (protected or (not require_protected and parent==ROOT/"runtime/releases")):
        raise CommandError("Use only a verified migration-stage runtime through the reviewed operator wrapper.")
    marker=release/".migration-stage-only"
    if not re.fullmatch(r"[a-f0-9]{40}",release.name) or not marker.is_file() or marker.is_symlink():
        raise CommandError("Verified migration-stage marker required.")
    manifest=json.loads((release/"manifest.json").read_text())
    if manifest.get("application")!="icommand360" or manifest.get("source_sha")!=release.name:
        raise CommandError("Migration-stage manifest identity mismatch.")
    return release


def reviewed_digest(pending):
    pins={BASELINE:BASELINE_BLOB,**{("operations",name):blob for name,blob in PINS.items()}}
    return digest_plan(BASELINE,CHAIN,pins,pending)


def inspect_reviewed_plan():
    verify_pinned_files(Path(__file__).resolve().parents[2]/"migrations")
    executor=MigrationExecutor(connection)
    executor.loader.check_consistent_history(connection)
    applied=MigrationRecorder(connection).applied_migrations()
    graph=executor.loader.graph
    if set(applied)-set(graph.nodes):raise ValueError("Unknown recorded migration history.")
    targets=graph.leaf_nodes()
    plan=executor.migration_plan(targets)
    pending=approved_suffix(applied,graph.leaf_nodes("operations"),
        [(m.app_label,m.name,backwards) for m,backwards in plan])
    for index,node in enumerate(CHAIN):
        migration=graph.nodes[node]
        predecessor=BASELINE if index==0 else CHAIN[index-1]
        if predecessor not in migration.dependencies or not migration.atomic:
            raise ValueError("Migration chain dependency or atomicity mismatch.")
        for op in migration.operations:
            if type(op) not in (migrations.CreateModel,migrations.AddField,migrations.AddConstraint):
                raise ValueError("Non-additive migration operation.")
            if type(op) is migrations.AddField and not (op.field.null or op.field.has_db_default()):
                raise ValueError("Existing-row insert compatibility not established.")
    return executor,targets,plan,pending


def apply_reviewed_suffix(expected_digest):
    # Caller must have established the transaction, advisory lock and operator
    # approval. The CI rehearsal invokes this same function on synthetic data.
    if connection.vendor!="postgresql" or not connection.in_atomic_block:
        raise ValueError("Atomic PostgreSQL transaction required.")
    executor,targets,plan,pending=inspect_reviewed_plan()
    if reviewed_digest(pending)!=expected_digest:
        raise ValueError("Migration plan changed since independent approval.")
    if pending:
        executor.migrate(targets,plan=plan)
    _,_,_,remaining=inspect_reviewed_plan()
    if remaining:raise ValueError("Unexpected pending migrations after atomic upgrade.")
    return len(pending)


class Command(BaseCommand):
    help="Report the exact missing additive migration suffix in a PostgreSQL READ ONLY transaction; never apply schema changes."

    def handle(self,*args,**options):
        checked_release()
        try:
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                    cursor.execute("SET LOCAL statement_timeout = '10s'")
                    cursor.execute("SET LOCAL lock_timeout = '2s'")
                    cursor.execute("SHOW transaction_read_only")
                    if cursor.fetchone()!=("on",):
                        raise CommandError("PostgreSQL read-only transaction not established.")
                _,_,_,pending=inspect_reviewed_plan()
                transaction.set_rollback(True)
        except (ValueError,OSError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write("INTEGRATED_PLAN_READ_ONLY_OK baseline="+BASELINE[1]+" target="+TARGET[1]+
            " pending="+str(len(pending)))
        for _,name in pending:self.stdout.write("PENDING_FORWARD "+name)
        self.stdout.write("PLAN_SHA256="+reviewed_digest(pending))
        self.stdout.write("NO_MIGRATION_APPLIED NO_SERVICES_SWITCHED")
