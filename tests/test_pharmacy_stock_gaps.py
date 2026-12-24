"""The stock screen's medicine table shows each medicine's allergy class, or 'None' when it has none."""
from django.urls import reverse

from patients.models import AllergenClass
from tests.test_clinical_modules import Base


class PharmacyStockAllergyClassTests(Base):
    def setUp(self):
        super().setUp()
        self.penicillins, _ = AllergenClass.objects.get_or_create(name="Penicillins")
        self.with_class = self.medicine("AMOX", generic_name="Amoxicillin")
        self.with_class.allergen_class = self.penicillins
        self.with_class.save()
        self.without_class = self.medicine("PARA")

    def test_allergy_class_name_shows_for_medicine_that_has_one(self):
        self.client.force_login(self.manager)
        response = self.client.get(reverse("pharmacy:stock"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Allergy class")
        self.assertContains(response, "Penicillins")

    def test_blank_allergy_class_shows_none(self):
        self.client.force_login(self.manager)
        response = self.client.get(reverse("pharmacy:stock"))
        row = response.content.decode().split('<tr class="hover:bg-slate-50">')
        paracetamol_row = next(r for r in row if "PARA" in r)
        self.assertIn(">None</span>", paracetamol_row)
        self.assertNotIn("Penicillins", paracetamol_row)
