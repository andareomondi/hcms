"""The ward stay is its own encounter. Bed-days and the discharge balance are billed to it, not to the visit."""
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from billing import services as billing
from billing.models import PriceItem
from triage import services as triage
from triage.services import FlowError
from wards import services as w
from wards.models import BedDay
from wards.services import WARD_STAY_TYPE
from tests.test_clinical_modules import Base

DISCHARGE = {"discharge_summary": "Improved", "discharge_destination": "Home", "follow_up": ""}
LONG_REASON = "Community-acquired pneumonia with fever, productive cough and hypoxia; needs oxygen and IV antibiotics."


class WardStayTests(Base):
    def setUp(self):
        super().setUp()
        self.ward = w.save_ward(self.admin, {"code": "MED", "name": "Medical"})
        self.bed = w.add_bed(self.admin, self.ward, {"label": "1"})
        price = PriceItem.objects.create(code="BED_STAY", name="Bed day", amount=Decimal("1500.00"))
        bed_type = w.save_bed_type(self.admin, {"name": "General", "price_item": str(price.pk)})
        w.set_bed_type(self.admin, self.bed, bed_type)
        self.consulting()

    def admit(self):
        return w.admit(self.doctor, self.enc, self.bed, {"admission_type": "EMERGENCY", "reason": LONG_REASON,
                                                         "diagnosis": "Pneumonia", "expected_discharge": ""})

    def test_admission_opens_a_separate_ward_stay(self):
        adm = self.admit()
        self.assertIsNotNone(adm.stay)
        self.assertNotEqual(adm.stay_id, self.enc.pk)
        self.assertEqual(adm.stay.encounter_type, WARD_STAY_TYPE)
        self.assertEqual(adm.stay.patient, self.patient)
        self.assertEqual(adm.billing_encounter, adm.stay)

    def test_reception_cannot_open_a_ward_stay(self):
        with self.assertRaises(FlowError):
            triage.open_encounter(self.reception, self.patient, encounter_type=WARD_STAY_TYPE,
                                  chief_complaint="Stay")

    def test_discharge_closes_the_stay(self):
        adm = self.admit()
        w.request_discharge(self.nurse, adm)
        w.approve_discharge(self.other_doctor, adm, DISCHARGE)
        adm.stay.refresh_from_db()
        self.assertEqual(adm.stay.status, "CLOSED")
        self.assertIsNotNone(adm.stay.closed_at)

    def test_bed_days_are_billed_to_the_stay_not_the_visit(self):
        adm = self.admit()
        adm.admitted_at = timezone.now() - timedelta(days=1)
        adm.save(update_fields=["admitted_at"])
        visit_before = billing.billed(self.enc)
        w.post_bed_days(self.billing_officer, today=timezone.localdate())
        self.assertTrue(BedDay.objects.filter(admission=adm).exists())
        self.assertTrue(adm.stay.charges.filter(description__startswith="Bed-day").exists())
        self.assertFalse(self.enc.charges.filter(description__startswith="Bed-day").exists())
        self.assertEqual(billing.billed(self.enc), visit_before)
