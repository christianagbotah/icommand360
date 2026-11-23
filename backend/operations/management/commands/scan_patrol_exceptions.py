"""Create persistent patrol warnings from overdue schedules and flagged observations."""
import json
from django.core.management.base import BaseCommand
from operations.patrol_exception_service import scan_overdue


class Command(BaseCommand):
    help = "Idempotently scan recent patrols for missed starts, overdue completions and flagged checkpoints."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=30, help="Recent history window (1-90 days).")

    def handle(self, *args, **options):
        days = options["days"]
        if not 1 <= days <= 90:
            self.stderr.write("days must be between 1 and 90.")
            return
        counts = scan_overdue(lookback_days=days)
        self.stdout.write(json.dumps({"patrol_alert_scan": "ok", "created": counts}))
