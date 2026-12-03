"""Posts today's bed-day charges for every admitted patient. Run once a day (cron or the host's scheduler).
It needs a user with the bed-day capability to act as the poster; the username is passed on the command line."""
from django.core.management.base import BaseCommand, CommandError

from wards import services


class Command(BaseCommand):
    help = "Post today's bed-day charges for admitted patients."

    def add_arguments(self, parser):
        parser.add_argument("--as-user", required=True, help="Email of an active user who may post bed-days.")

    def handle(self, *args, **options):
        from django.contrib.auth import get_user_model
        user = get_user_model().objects.filter(email=options["as_user"], is_active=True).first()
        if user is None:
            raise CommandError("No active user with that email.")
        posted = services.post_bed_days(user)
        self.stdout.write(f"Posted {posted} bed-day charge(s).")
