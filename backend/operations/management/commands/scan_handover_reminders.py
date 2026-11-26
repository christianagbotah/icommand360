from django.core.management.base import BaseCommand
from operations.handover_reminder_service import scan_handover_reminders


class Command(BaseCommand):
    help = "Create deduplicated internal reminders for currently overdue handovers."

    def handle(self, *args, **options):
        count = scan_handover_reminders()
        self.stdout.write(self.style.SUCCESS(f"Created {count} internal handover reminders."))
