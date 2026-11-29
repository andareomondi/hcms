from django.core.management.base import BaseCommand

from clocking.services import auto_close_overdue


class Command(BaseCommand):
    help = "Close open shifts that have passed the maximum length. The scheduler runs this every few minutes."

    def handle(self, *args, **options):
        closed = auto_close_overdue()
        self.stdout.write(f"Auto-closed {len(closed)} shift(s).")
