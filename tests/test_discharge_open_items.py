"""Discharge is refused while the visit still has an open prescription. Nursing tasks are not modelled yet."""
from decimal import Decimal

from billing.models import PriceItem
from wards import services as w
from wards.services import WardError
from tests.test_clinical_modules import Base

DISCHARGE = {"discharge_summary": "Improved", "discharge_destination": "Home", "follow_up": ""}
LONG_REASON = "Community-acquired pneumonia with fever, productive cough and hypoxia; needs oxygen and IV antibiotics."


class DischargeOpenItemsTests(Base):
    def setUp(self):
        super().setUp()
        self.ward = w.save_ward(self.admin, {"code": "MED", "name": "Medical"})
        self.bed = w.add_bed(self.admin, self.ward, {"label": "1"})
        price = PriceItem.objects.create(code="BED_OPEN", name="Bed day", amount=Decimal("1500.00"))
        bed_type = w.save_bed_type(self.admin, {"name": "General", "price_item": str(price.pk)})
        w.set_bed_type(self.admin, self.bed, bed_type)
        self.consulting()

    def test_open_prescription_blocks_discharge_until_it_is_resolved(self):
        adm = w.admit(self.doctor, self.enc, self.bed, {"admission_type": "EMERGENCY", "reason": LONG_REASON,
                                                        "diagnosis": "Pneumonia", "expected_discharge": ""})
        self.rx(self.medicine())
        w.request_discharge(self.nurse, adm)
        with self.assertRaises(WardError):
            w.approve_discharge(self.other_doctor, adm, DISCHARGE)
        adm.refresh_from_db()
        self.assertEqual(adm.status, "DISCHARGE_REQUESTED")
