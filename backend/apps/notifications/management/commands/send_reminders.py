from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.notifications.reminders import send_reminders


class Command(BaseCommand):
    help = "Send due-date reminders. Safe to run as often as you like (e.g. hourly from cron)."

    def handle(self, *args, **options):
        counts = send_reminders(timezone.localdate())
        self.stdout.write(", ".join(f"{k}: {v}" for k, v in counts.items()))
