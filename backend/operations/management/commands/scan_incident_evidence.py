"""Opt-in private evidence scanner for previously quarantined files.

Default invocation is read-only. --apply requires a configured local ClamAV
daemon socket. Never deletes evidence, even if malware is detected.
"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from operations.control_room_evidence_scan import scan_stream
from operations.control_room_evidence_storage import verified_open
from operations.models import AuditEvent, IncidentEvidence


class Command(BaseCommand):
    help = "Inspect or scan quarantined incident evidence via local ClamAV INSTREAM"

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Perform scanning and record auditable results")
        parser.add_argument("--limit", type=int, default=100, help="Max records per invocation (1-1000)")

    def handle(self, *args, **options):
        limit=options["limit"]
        if not 1 <= limit <= 1000:
            raise CommandError("--limit must be between 1 and 1000")
        if options["apply"] and not getattr(settings, "IC_EVIDENCE_CLAMD_SOCKET", ""):
            raise CommandError("ClamAV Unix socket not configured; scanning cannot claim a clean verdict.")
        ids=list(IncidentEvidence.objects.filter(
            storage_key__isnull=False,
            scan_status__in=[
                IncidentEvidence.ScanStatus.UNSCANNED,
                IncidentEvidence.ScanStatus.ERROR,
            ],
        ).order_by("pk").values_list("pk", flat=True)[:limit])
        counts={"selected":len(ids),"clean":0,"infected":0,"error":0,"unscanned":0}
        if options["apply"]:
            for evidence_id in ids:
                with transaction.atomic():
                    item=IncidentEvidence.objects.select_for_update().select_related(
                        "case","case__incident"
                    ).get(pk=evidence_id)
                    if item.scan_status not in (
                        IncidentEvidence.ScanStatus.UNSCANNED,
                        IncidentEvidence.ScanStatus.ERROR,
                    ):
                        continue
                    try:
                        opened=verified_open(item)
                    except Exception:
                        result,engine=IncidentEvidence.ScanStatus.ERROR,"checksum-verification"
                    else:
                        with opened:
                            result,engine=scan_stream(opened)
                    # No successful scan verdict or unavailable scanner may be marked clean.
                    if result not in (
                        IncidentEvidence.ScanStatus.CLEAN,
                        IncidentEvidence.ScanStatus.INFECTED,
                    ):
                        result=IncidentEvidence.ScanStatus.ERROR
                    item.scan_status=result
                    item.scan_engine=engine
                    item.scan_checked_at=timezone.now()
                    item.save(update_fields=["scan_status","scan_engine","scan_checked_at"])
                    AuditEvent.objects.create(
                        actor=None,
                        organisation_id=item.case.incident.organisation_id,
                        resource="IncidentEvidence",resource_id=str(item.pk),
                        action="control_room_evidence_malware_scan",
                        changes={
                            "case_id":item.case_id,
                            "branch_id":item.case.incident.branch_id,
                            "result":result,
                            "engine":engine,
                            "malware_quarantine":result != IncidentEvidence.ScanStatus.CLEAN,
                            "scanned_at":item.scan_checked_at.isoformat(),
                        },
                    )
                    counts[result]+=1
        self.stdout.write(
            f"evidence_scan {'applied' if options['apply'] else 'dry_run'} "
            + " ".join(f"{key}={value}" for key,value in counts.items())
        )
