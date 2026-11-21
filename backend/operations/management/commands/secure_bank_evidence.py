"""Safely inspect, encrypt legacy, or rotate encrypted original bank evidence.

Default is dry-run. --apply transforms one statement per transaction with
select_for_update, preserving original CSV SHA-256, original bank entries,
and immutable audit events. No CSV bytes or keys ever appear in stdout.
"""
import hashlib
import hmac

from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction

from operations.bank_evidence_crypto import (
    EvidenceIntegrityError, decrypt_evidence, encrypt_evidence,
    evidence_key_id, keyring_status, verify_statement
)
from operations.models import BankStatementImport


class Command(BaseCommand):
    help = "Check and optionally encrypt/rotate bank CSV evidence with IC_BANK_EVIDENCE_KEYS."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Actually encrypt legacy bytes and rotate old-key ciphertext")
        parser.add_argument("--fail-if-legacy", action="store_true", help="Fail if any bank evidence record is still unencrypted")

    def handle(self, *args, **options):
        try:
            status = keyring_status()
        except Exception as error:
            raise CommandError("Bank evidence key configuration unavailable or invalid.") from error
        current = status["active_key_id"]
        counts = {"verified": 0, "legacy": 0, "rotated": 0, "active": 0}
        ids = BankStatementImport.objects.order_by("pk").values_list("pk", flat=True)
        for statement_id in ids.iterator(chunk_size=100):
            # Serializes with other maintenance operators; one record per DB
            # transaction avoids locking the whole organisation.
            with transaction.atomic():
                row = BankStatementImport.objects.select_for_update().get(pk=statement_id)
                content = bytes(row.raw_csv)
                encrypted = content.startswith(b"ICB1:")
                try:
                    if encrypted:
                        former = evidence_key_id(content)
                        raw = verify_statement(row)
                        if former != current:
                            counts["rotated"] += 1
                            if options["apply"]:
                                row.raw_csv = encrypt_evidence(
                                    raw, row.organisation_id, row.branch_id,
                                    row.bank_account_id, row.sha256
                                )
                                row.save(update_fields=["raw_csv"])
                        else:
                            counts["active"] += 1
                    else:
                        counts["legacy"] += 1
                        if not content or len(content) > 262144 or not hmac.compare_digest(
                            hashlib.sha256(content).hexdigest(), row.sha256
                        ):
                            raise EvidenceIntegrityError("Original source hash verification failed.")
                        if options["fail_if_legacy"]:
                            raise EvidenceIntegrityError("Unencrypted legacy bank statement evidence remains.")
                        if options["apply"]:
                            row.raw_csv = encrypt_evidence(
                                content, row.organisation_id, row.branch_id,
                                row.bank_account_id, row.sha256
                            )
                            row.save(update_fields=["raw_csv"])
                    counts["verified"] += 1
                except (EvidenceIntegrityError, ValueError, ImproperlyConfigured) as error:
                    # Do not reveal the source CSV or decryption keys.
                    raise CommandError(
                        f"Evidence record {statement_id} failed authentication or requires a missing key; no change committed for this row."
                    ) from error
        self.stdout.write(
            f"Bank evidence {'APPLY' if options['apply'] else 'DRY RUN'}: "
            f"{counts['verified']} verified, {counts['legacy']} legacy, "
            f"{counts['rotated']} older-key, {counts['active']} current-key; "
            f"active key identifier {current}. Source CSV bytes and keys withheld."
        )
        if not options["apply"] and (counts["legacy"] or counts["rotated"]):
            self.stdout.write(
                "No records changed. Run --apply with a verified backup and all decryption keys available."
            )
