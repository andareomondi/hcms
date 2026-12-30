from datetime import date

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from licence import keys


class Command(BaseCommand):
    help = "Prints a signed licence key for one hospital install. See docs/licence.md."

    def add_arguments(self, parser):
        parser.add_argument("--hospital", required=True)
        parser.add_argument("--expires", required=True, help="Expiry date, YYYY-MM-DD.")
        parser.add_argument("--max-users", type=int, required=True)
        parser.add_argument("--modules", default="", help="Comma-separated list, for example wards,lab.")

    def handle(self, *args, **options):
        try:
            expires = date.fromisoformat(options["expires"])
        except ValueError as exc:
            raise CommandError("--expires must be a date like 2027-06-30.") from exc
        if not options["hospital"].strip():
            raise CommandError("--hospital cannot be empty.")
        path = keys.key_path()
        if not path.exists():
            raise CommandError(f"No signing key found at {path}. Run licence_keygen first.")
        try:
            private_key = keys.load_private_key(path.read_bytes())
        except (OSError, ValueError, keys.LicenceError) as exc:
            raise CommandError(f"Could not read the signing key at {path}: {exc}") from exc
        modules = [m.strip() for m in options["modules"].split(",") if m.strip()]
        token = keys.make_token(private_key, hospital=options["hospital"].strip(), expires=expires,
                                max_users=options["max_users"], modules=modules)
        public = settings.LICENCE_PUBLIC_KEY
        if public:  # check the new token before handing it out
            keys.verify_token(token, public)
        self.stdout.write(token)
