"""The legacy consultation room, joined to the combined logic. Each port is checked end to end."""
from decimal import Decimal

from django.urls import reverse

from billing.models import PriceItem
from lab.models import LabOrder, TestCatalogue
from pharmacy.models import Prescription
from tests.test_clinical_modules import Base

LONG_REASON = "Admitted for observation after a fall with a head injury and rising blood pressure readings overnight."


class LegacyConsultationTests(Base):
    def setUp(self):
        super().setUp()
        self.entry = self.consulting()
        self.client.force_login(self.doctor)
        self.url = reverse("doctors_portal:consultation", args=[self.enc.pk])

    def _lab_test(self, code="FBC", name="Full blood count"):
        price = PriceItem.objects.create(code=f"P_{code}", name=name, amount=Decimal("500.00"))
        return TestCatalogue.objects.create(code=code, name=name, specimen="Blood", unit="g/dL", price_item=price)

    def test_page_uses_the_legacy_headings_and_actions(self):
        page = self.client.get(self.url)
        self.assertContains(page, "+ Prescribe")
        self.assertContains(page, "+ Order lab tests")
        self.assertContains(page, "+ Request scan")
        self.assertContains(page, "Notes &amp; diagnosis")
        self.assertContains(page, "Clinical history")
        self.assertContains(page, "Prescribe Medicine")

    def test_formulary_search_needs_two_letters_and_finds_priced_medicines(self):
        med = self.medicine()
        short = self.client.get(reverse("doctors_portal:formulary_search", args=[self.enc.pk]), {"q": "P"})
        self.assertContains(short, "Type at least two letters")
        found = self.client.get(reverse("doctors_portal:formulary_search", args=[self.enc.pk]),
                                {"q": med.generic_name[:4]})
        self.assertContains(found, med.generic_name if not med.brand_name else med.brand_name)
        self.assertContains(found, "pick(")

    def test_prescribe_accepts_the_legacy_fields_and_keeps_the_route(self):
        med = self.medicine()
        self.client.post(reverse("doctors_portal:prescribe", args=[self.enc.pk]), {
            "source": "FORMULARY", "medication_id": str(med.pk), "route": "ORAL", "dose_text": "2 tablets",
            "frequency": "BID", "duration_days": "5", "quantity": "10"})
        rx = Prescription.objects.get(encounter=self.enc, medicine=med)
        self.assertEqual(rx.dose, "2 tablets")
        self.assertEqual(rx.frequency, "BID")
        self.assertIn("Route: ORAL", rx.instructions)

    def test_external_purchase_is_refused_until_it_is_built(self):
        med = self.medicine()
        self.client.post(reverse("doctors_portal:prescribe", args=[self.enc.pk]), {
            "source": "EXTERNAL", "medication_id": str(med.pk), "dose_text": "1", "frequency": "OD",
            "duration_days": "1", "quantity": "1"})
        self.assertFalse(Prescription.objects.filter(encounter=self.enc).exists())

    def test_admission_needs_a_reason_of_at_least_100_characters(self):
        self.client.post(reverse("doctors_portal:admit", args=[self.enc.pk]), {"reason": "Too short"})
        from wards.models import Admission
        self.assertFalse(Admission.objects.filter(patient=self.enc.patient).exists())

    def test_lab_order_from_the_modal_needs_a_clinical_indication(self):
        test = self._lab_test()
        self.client.post(reverse("doctors_portal:order_lab", args=[self.enc.pk]),
                         {"test_ids": [str(test.pk)], "indication": ""})
        self.assertFalse(LabOrder.objects.filter(encounter=self.enc).exists())

    def test_lab_order_from_the_modal_stores_the_indication(self):
        test = self._lab_test()
        self.client.post(reverse("doctors_portal:order_lab", args=[self.enc.pk]),
                         {"test_ids": [str(test.pk)], "indication": "Fever for three days"})
        order = LabOrder.objects.get(encounter=self.enc, test=test)
        self.assertEqual(order.indication, "Fever for three days")

    def test_note_accepts_the_legacy_field_names(self):
        self.client.post(reverse("doctors_portal:add_note", args=[self.enc.pk]), {
            "presenting_complaint": "Cough", "examination_notes": "Chest clear", "diagnosis": "URTI",
            "treatment_plan": "Fluids"})
        from doctors_portal.models import ClinicalNote
        note = ClinicalNote.objects.get(encounter=self.enc)
        self.assertEqual((note.examination, note.plan), ("Chest clear", "Fluids"))
