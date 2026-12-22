"""
Regression tests for the admission and payment-gate holes found in the review of rebuild/combined.

Each test describes behaviour the README promises. They fail on the code as it was before the fix.
"""
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError

from billing import services as billing
from billing.models import PriceItem
from tests.test_clinical_modules import Base
from wards import services as w
from wards.models import Admission
from wards.services import WardError

LONG_REASON = "Community-acquired pneumonia with fever, productive cough and hypoxia; needs oxygen and IV antibiotics."
DISCHARGE = {"discharge_summary": "Improved", "discharge_destination": "Home", "follow_up": ""}


class GateRegressionTests(Base):
    def setUp(self):
        super().setUp()
        self.ward = w.save_ward(self.admin, {"code": "MED", "name": "Medical"})
        self.bed = w.add_bed(self.admin, self.ward, {"label": "1"})
        price = PriceItem.objects.create(code="BED_REG", name="Bed day", amount=Decimal("1500.00"))
        bed_type = w.save_bed_type(self.admin, {"name": "General", "price_item": str(price.pk)})
        w.set_bed_type(self.admin, self.bed, bed_type)
        self.bed_price = price
        self.consulting()

    def _data(self, reason=LONG_REASON):
        return {"admission_type": "EMERGENCY", "reason": reason, "diagnosis": "Pneumonia",
                "expected_discharge": ""}

    def test_admission_reason_must_be_at_least_100_characters_on_every_route(self):
        # The rule lives in the doctor's legacy form. The ward service must enforce it too.
        with self.assertRaises(ValidationError):
            w.admit(self.doctor, self.enc, self.bed, self._data(reason="Pneumonia"))
        self.assertFalse(Admission.objects.filter(encounter=self.enc).exists())

    def test_only_the_doctor_assigned_to_the_visit_can_admit_it(self):
        # The legacy form checks assignment. The ward route must not admit a visit that is someone else's.
        with self.assertRaises((PermissionDenied, ValidationError, WardError)):
            w.admit(self.other_doctor, self.enc, self.bed, self._data())
        self.assertFalse(Admission.objects.filter(encounter=self.enc).exists())

    def test_discharge_is_blocked_while_a_bed_day_is_still_provisional(self):
        # New charges start PROVISIONAL. The discharge check counts only APPROVED charges, so an
        # unapproved bed-day would let the patient leave owing money.
        adm = w.admit(self.doctor, self.enc, self.bed, self._data())
        billing.create_service_charge(self.billing_officer, adm.billing_encounter, price_item=self.bed_price,
                                      description="Bed-day test")
        w.request_discharge(self.nurse, adm)
        with self.assertRaises(WardError):
            w.approve_discharge(self.other_doctor, adm, DISCHARGE)
        adm.refresh_from_db()
        self.assertEqual(adm.status, "DISCHARGE_REQUESTED")
