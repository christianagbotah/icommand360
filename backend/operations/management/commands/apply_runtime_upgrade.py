"""Explicit integrated upgrade from a protected, independently approved runtime.

Only the reviewed root operator wrapper may supply production approval.
This command never changes service pointers, runs a reverse migration or fakes history.
"""
import re
from django.core.management.base import BaseCommand,CommandError
from django.db import connection,transaction
from .plan_runtime_upgrade import checked_release,inspect_reviewed_plan,reviewed_digest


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
    help="Apply the exact independently reviewed additive suffix atomically."

    def add_arguments(self,parser):
        parser.add_argument("--source-sha",required=True)
        parser.add_argument("--plan-sha256",required=True)

    def handle(self,*args,**options):
        release=checked_release(require_protected=True)
        source=options["source_sha"]
        digest=options["plan_sha256"]
        if release.name!=source or not re.fullmatch(r"[a-f0-9]{64}",digest):
            raise CommandError("Exact approved source and plan identity required.")
        try:
            with transaction.atomic(durable=True):
                with connection.cursor() as cursor:
                    cursor.execute("SET LOCAL statement_timeout = '60s'")
                    cursor.execute("SET LOCAL lock_timeout = '2s'")
                    cursor.execute("SELECT pg_try_advisory_xact_lock(360,50)")
                    if cursor.fetchone()!=(True,):
                        raise CommandError("Another reviewed migration holds the database lock.")
                count=apply_reviewed_suffix(digest)
                with connection.cursor() as cursor:
                    cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        except (ValueError,OSError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write("ATOMIC_FORWARD_UPGRADE_COMMITTED count="+str(count))
        self.stdout.write("NO_SERVICES_SWITCHED NO_REVERSE_MIGRATION")
