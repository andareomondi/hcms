"""The catalogue seeder fills test catalogues once, records prices through the billing helper, and
refuses to run outside debug mode."""
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from lab.models import TestCatalogue
from pharmacy.models import Medicine
from wards.models import Bed, BedType, Ward
from surgery.models import SurgicalProcedure
from rules import Role
from tests.helpers import staff_member, superuser


class SeedCatalogueTests(TestCase):
    def setUp(self):
        self.root = superuser("seedroot@hospital.local")

    @override_settings(DEBUG=True)
    def test_seeds_once_and_is_repeatable(self):
        call_command("seed_catalogues", verbosity=0)
        medicines = Medicine.objects.count()
        self.assertGreater(medicines, 0)
        self.assertIsNotNone(Medicine.objects.get(code="PARA500").price)
        self.assertGreater(TestCatalogue.objects.count(), 0)
        self.assertGreater(SurgicalProcedure.objects.count(), 0)
        self.assertEqual(Bed.objects.filter(bed_type__isnull=True).count(), 0)
        call_command("seed_catalogues", verbosity=0)
        self.assertEqual(Medicine.objects.count(), medicines)

    @override_settings(DEBUG=True)
    def test_prices_are_recorded_in_history(self):
        call_command("seed_catalogues", verbosity=0)
        medicine = Medicine.objects.get(code="PARA500")
        self.assertGreaterEqual(medicine.history.count(), 1)

    @override_settings(DEBUG=False)
    def test_refuses_outside_debug(self):
        with self.assertRaises(CommandError):
            call_command("seed_catalogues", verbosity=0)
