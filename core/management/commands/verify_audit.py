from django.core.management.base import BaseCommand

from core.audit import verify_chain


class Command(BaseCommand):
    help = "Checks that no audit row has been altered (recomputes every checksum)."

    def handle(self, *args, **options):
        ok, bad = verify_chain()
        if ok:
            self.stdout.write(self.style.SUCCESS("Audit chain intact."))
        else:
            self.stderr.write(self.style.ERROR(f"Audit chain broken at row {bad}."))
            raise SystemExit(1)
