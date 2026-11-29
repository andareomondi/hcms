import getpass

from django.core.management.base import BaseCommand, CommandError

from staff.models import User


class Command(BaseCommand):
    help = "Create the first superuser from the server. The app never creates it."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)
        parser.add_argument("--first-name", required=True)
        parser.add_argument("--last-name", required=True)

    def handle(self, *args, **opts):
        if User.objects.filter(is_superuser=True).exists():
            raise CommandError("A superuser already exists. Use the admin site to manage accounts.")
        password = getpass.getpass("Password: ")
        if password != getpass.getpass("Repeat password: "):
            raise CommandError("Passwords do not match.")
        User.objects.create_superuser(email=opts["email"], password=password,
                                      first_name=opts["first_name"], last_name=opts["last_name"])
        self.stdout.write(self.style.SUCCESS(f"Superuser {opts['email']} created."))
