from django.core.management.base import BaseCommand

from pharmacy.services import reconcile_serials


class Command(BaseCommand):
    help = "Check that each batch's ledger on-hand equals the doses left in its packs. Changes nothing."

    def handle(self, *args, **opts):
        rows = reconcile_serials()
        for row in rows:
            self.stdout.write(self.style.ERROR(
                f"{row['batch'].medicine} batch {row['batch'].batch_number}: ledger {row['ledger']}, "
                f"packs {row['packs']}, difference {row['difference']}"))
        if rows:
            raise SystemExit(f"{len(rows)} batch(es) out of step. Investigate before dispensing more.")
        self.stdout.write(self.style.SUCCESS("Ledger and packs agree for every batch."))
