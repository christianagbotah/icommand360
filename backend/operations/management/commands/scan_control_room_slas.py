"""Run idempotent control-room SLA checks from the private server."""
import json
from django.core.management.base import BaseCommand, CommandError
from operations.control_room_alert_service import scan_slas
from operations.control_room_assignment_service import scan_unanswered_assignments, scan_hq_escalations


class Command(BaseCommand):
    help = "Scan recent control-room cases for missed acknowledgment/response deadlines."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=30,
                            help="Scan cases opened within this many days (1-90).")

    def handle(self, *args, **options):
        days = options["days"]
        if not 1 <= days <= 90:
            raise CommandError("--days must be between 1 and 90.")
        count = scan_slas(lookback_days=days)
        assigned = scan_unanswered_assignments(lookback_days=days)
        hq = scan_hq_escalations(lookback_days=days)
        self.stdout.write(json.dumps({
            "control_room_sla_scan": "ok",
            "created": count,
            "assignment_escalations_created": assigned,
            "head_office_followups_created": hq,
        }))
