"""Read-only integrated migration preflight for a checksum-verified staged release."""
from pathlib import Path
import os
from django.conf import settings
from django.core.management.base import BaseCommand,CommandError
from django.db import connection,transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.recorder import MigrationRecorder
from operations.runtime_upgrade_plan import BASELINE,CHAIN,TARGET,approved_suffix,verify_pinned_files

ROOT=Path("/home/lightworld/webapps/cedar-command360")
EVIDENCE_ROOT=ROOT/"backend/private-evidence"


class Command(BaseCommand):
    help="Report the exact missing additive migration suffix in a PostgreSQL READ ONLY transaction; never apply schema changes."

    def handle(self,*args,**options):
        if connection.vendor!="postgresql":
            raise CommandError("PostgreSQL required for migration preflight.")
        if settings.DEBUG or os.environ.get("DJANGO_TESTING")=="1":
            raise CommandError("Use the separate synthetic rehearsal command for testing.")
        if settings.IC_EVIDENCE_ROOT!=EVIDENCE_ROOT.resolve() or any((
            settings.IC_EVIDENCE_ALLOW_REAL_CLIENT_UPLOADS,
            settings.IC_CLIENT_SERVICE_RELEASE_ENABLED,
            settings.IC_POST_PROOF_ENABLED,
            settings.IC_LOCAL_LOCATION_PREVIEW_ENABLED,
        )):
            raise CommandError("Evidence path or safety flags do not match the reviewed deployment policy.")
        release=Path(__file__).resolve().parents[4]
        if release.parent!=ROOT/"runtime/releases" or not (release/".migration-stage-only").is_file():
            raise CommandError("Use only a verified migration-stage runtime through the reviewed operator wrapper.")
        try:
            verify_pinned_files(Path(__file__).resolve().parents[2]/"migrations")
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                    cursor.execute("SET LOCAL statement_timeout = '10s'")
                    cursor.execute("SET LOCAL lock_timeout = '2s'")
                    cursor.execute("SHOW transaction_read_only")
                    if cursor.fetchone()!=("on",):
                        raise CommandError("PostgreSQL read-only transaction not established.")
                executor=MigrationExecutor(connection)
                executor.loader.check_consistent_history(connection)
                applied=MigrationRecorder(connection).applied_migrations()
                graph=executor.loader.graph
                unknown=set(applied)-set(graph.nodes)
                # This project has no squashed migrations. Any extra database
                # history must be explained before a release can advance.
                if unknown:raise ValueError("Unknown recorded migration history.")
                plan=executor.migration_plan(graph.leaf_nodes())
                pending=approved_suffix(applied,graph.leaf_nodes("operations"),
                    [(m.app_label,m.name,backwards) for m,backwards in plan])
                for index,node in enumerate(CHAIN):
                    migration=graph.nodes[node]
                    predecessor=BASELINE if index==0 else CHAIN[index-1]
                    if predecessor not in migration.dependencies:
                        raise ValueError("Migration chain dependency mismatch.")
                # Read-only transaction is deliberately rolled back, even on
                # success. No migration recorder/table writes or data changes.
                transaction.set_rollback(True)
        except (ValueError,OSError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write("INTEGRATED_PLAN_READ_ONLY_OK baseline="+BASELINE[1]+" target="+TARGET[1]+
            " pending="+str(len(pending)))
        for _,name in pending:self.stdout.write("PENDING_FORWARD "+name)
        self.stdout.write("NO_MIGRATION_APPLIED NO_SERVICES_SWITCHED")
