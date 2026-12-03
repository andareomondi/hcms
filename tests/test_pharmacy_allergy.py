from django.core.exceptions import ValidationError
from django.test import TestCase

import patients.services as ps
from patients.models import AllergenClass, Allergen
from pharmacy import services as ph
from pharmacy.models import Prescription
from tests.test_clinical_modules import Base


class PrescribingAllergyTests(Base):
    def record(self, substance):
        ps.record_allergy(self.triage_nurse, self.patient, substance=substance, category="DRUG", severity="SEVERE")

    def test_matching_allergy_blocks_the_prescription(self):
        self.record("Paracetamol")
        with self.assertRaises(ValidationError) as ctx:
            self.rx(self.medicine("PARA"))
        self.assertIn("allergy", ctx.exception.messages[0].lower())
        self.assertEqual(Prescription.objects.count(), 0)

    def test_override_reason_lets_it_through_and_is_stored(self):
        self.record("Paracetamol")
        med = self.medicine("PARA")
        ph.prescribe(self.doctor, self.enc, med, {"dose": "1", "frequency": "TDS", "duration_days": "3",
                                                  "quantity": "9", "allergy_override_reason": "Only option, observed"})
        rx = Prescription.objects.get()
        self.assertEqual(rx.allergy_override_reason, "Only option, observed")

    def test_class_allergy_blocks_other_members_of_the_class(self):
        cls = AllergenClass.objects.create(name="NSAIDs")
        Allergen.objects.create(allergen_class=cls, name="Aspirin", category="DRUG")
        self.record("Aspirin")
        med = self.medicine("IBU", generic_name="Ibuprofen")
        med.allergen_class = cls
        med.save()
        with self.assertRaises(ValidationError):
            self.rx(med)

    def test_no_allergy_means_no_block(self):
        self.assertEqual(self.rx(self.medicine("PARA")).allergy_override_reason, "")
