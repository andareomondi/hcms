"""
Terminal-only demo mode for one superuser (at most 48 hours). Not linked from any page.

  manage.py demo_mode grant --user admin@hospital.example            # 48 hours
  manage.py demo_mode grant --user admin@hospital.example --hours 6
  manage.py demo_mode revoke --user admin@hospital.example
  manage.py demo_mode status --user admin@hospital.example
"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from access import demo_mode


class Command(BaseCommand):
    help = "Grant, revoke or show the time-limited demo mode of a superuser (terminal only)."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["grant", "revoke", "status"])
        parser.add_argument("--user", required=True, help="Email (username) of an active superuser.")
        parser.add_argument("--hours", type=int, default=demo_mode.MAX_HOURS,
                            help=f"Grant length in hours, 1 to {demo_mode.MAX_HOURS}. Default {demo_mode.MAX_HOURS}.")

    def handle(self, *args, **opts):
        User = get_user_model()
        try:
            user = User.objects.get(**{User.USERNAME_FIELD: opts["user"]})
        except User.DoesNotExist:
            raise CommandError("No such user.")
        try:
            if opts["action"] == "grant":
                row = demo_mode.grant(user, hours=opts["hours"])
                self.stdout.write(f"Demo mode granted to {opts['user']} until {row.expires_at:%Y-%m-%d %H:%M} UTC.")
            elif opts["action"] == "revoke":
                count = demo_mode.revoke(user)
                self.stdout.write(f"Demo mode revoked for {opts['user']}." if count else "No active demo mode to revoke.")
            else:
                row = demo_mode.active_grant(user)
                self.stdout.write(f"Active until {row.expires_at:%Y-%m-%d %H:%M} UTC." if row else "Demo mode is not active.")
        except demo_mode.DemoModeError as exc:
            raise CommandError(str(exc))
