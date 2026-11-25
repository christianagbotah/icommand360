"""Read-only end-to-end malware scanner readiness check.

Uses a standard harmless EICAR test string in RAM, never on disk or inside
incident evidence. A clean file and EICAR MUST return different verdicts.
"""
from io import BytesIO

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from operations.control_room_evidence_scan import (
    _signature_database_fresh, scan_stream,
)
from operations.models import IncidentEvidence

EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


class Command(BaseCommand):
    help = "Verify local ClamAV socket and current signatures; fail closed on any problem"

    def handle(self, *args, **kwargs):
        if not getattr(settings, "IC_EVIDENCE_CLAMD_SOCKET", ""):
            raise CommandError("Private antivirus socket not configured for this application.")
        if not _signature_database_fresh():
            raise CommandError("Antivirus definitions missing or stale; keep evidence quarantined.")
        if len(EICAR) != 68:
            raise CommandError("Internal test fixture is not the standard antivirus test.")
        clean, _ = scan_stream(BytesIO(b"iCommand360 benign in-memory scanner check"))
        infected, _ = scan_stream(BytesIO(EICAR))
        if (clean != IncidentEvidence.ScanStatus.CLEAN
                or infected != IncidentEvidence.ScanStatus.INFECTED):
            raise CommandError(
                "Antivirus failed dual-verdict self-test. Evidence must remain quarantined."
            )
        self.stdout.write("evidence_scanner ready=1 benign=clean eicar=infected")
