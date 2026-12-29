"""seed_reference: departments and the standard lab and imaging catalogues. Idempotent, priced, no clinical ranges."""
from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from lab.models import TestCatalogue
from pharmacy.models import Medicine, StockBatch
from radiology.models import ImagingProcedure
from staff.management.commands.seed_reference import IMAGING, LAB_TESTS, MEDICINES
from tests.helpers import ensure_counter, superuser


class SeedReferenceCatalogueTests(TestCase):
    def setUp(self):
        ensure_counter()
        superuser()

    def run_seed(self):
        out = StringIO()
        call_command("seed_reference", stdout=out)
        return out.getvalue()

    def test_standard_lab_and_imaging_catalogues_are_seeded_with_the_default_price(self):
        self.run_seed()
        self.assertEqual(TestCatalogue.objects.count(), len(LAB_TESTS))
        self.assertEqual(ImagingProcedure.objects.count(), len(IMAGING))
        for record in list(TestCatalogue.objects.all()) + list(ImagingProcedure.objects.all()):
            self.assertEqual(record.price, Decimal("500.00"), record.code)

    def test_clinical_reference_ranges_are_never_seeded(self):
        self.run_seed()
        self.assertFalse(TestCatalogue.objects.exclude(ref_low=None).exists())
        self.assertFalse(TestCatalogue.objects.exclude(ref_high=None).exists())

    def test_running_twice_adds_nothing_and_keeps_existing_prices(self):
        self.run_seed()
        changed = TestCatalogue.objects.get(code="FBC")
        changed.price = Decimal("750.00")
        changed.save()
        self.run_seed()
        self.assertEqual(TestCatalogue.objects.count(), len(LAB_TESTS))
        self.assertEqual(ImagingProcedure.objects.count(), len(IMAGING))
        self.assertEqual(TestCatalogue.objects.get(code="FBC").price, Decimal("750.00"))

    def test_without_a_superuser_items_are_created_and_priced_on_the_next_run(self):
        from staff.models import User
        User.objects.filter(is_superuser=True).update(is_active=False)
        out = self.run_seed()
        self.assertIn("No superuser yet", out)
        self.assertIsNone(TestCatalogue.objects.get(code="HB").price)
        User.objects.filter(is_superuser=True).update(is_active=True)
        self.run_seed()
        self.assertEqual(TestCatalogue.objects.get(code="HB").price, Decimal("500.00"))

    def test_standard_medicines_are_seeded_priced_and_with_no_stock(self):
        self.run_seed()
        self.assertEqual(Medicine.objects.count(), len(MEDICINES))
        self.assertFalse(StockBatch.objects.exists())
        paracetamol = Medicine.objects.get(code="PARA500")
        self.assertEqual(paracetamol.price, Decimal("5.00"))

    def test_running_again_does_not_duplicate_medicines_or_change_prices(self):
        self.run_seed()
        med = Medicine.objects.get(code="PARA500")
        med.price = Decimal("9.00")
        med.save()
        self.run_seed()
        self.assertEqual(Medicine.objects.count(), len(MEDICINES))
        med.refresh_from_db()
        self.assertEqual(med.price, Decimal("9.00"))

