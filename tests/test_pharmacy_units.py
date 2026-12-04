"""Stock, prescriptions and charges are all in single units. A pack-stocked medicine is charged per single unit."""
from decimal import Decimal

from pharmacy import services as ph
from pharmacy.models import StockUnit
from tests.test_pharmacy_step3 import FUTURE
from tests.test_clinical_modules import Base


class DispensingUnitTests(Base):
    def setUp(self):
        super().setUp()
        self.med = self.medicine("PACKED", price="10.00")
        self.med.stock_unit = StockUnit.objects.create(name="Pack of 10 tablets", units_per_pack=10)
        self.med.save()

    def test_packs_received_become_single_units_in_stock(self):
        batch = ph.receive_stock(self.manager, self.med, {"batch_number": "U1", "expiry_date": FUTURE, "packs": "3"})
        self.assertEqual(ph.on_hand(batch), 30)

    def test_charge_is_price_per_single_unit_times_units_dispensed(self):
        batch = ph.receive_stock(self.manager, self.med, {"batch_number": "U1", "expiry_date": FUTURE, "packs": "3"})
        rx = self.rx(self.med, 5)
        record = self.dispense_checked(rx, 5)
        self.assertEqual(record.charge.amount, Decimal("50.00"))  # 5 tablets at KES 10, not 5 packs
        self.assertEqual(ph.on_hand(batch), 25)                 # 5 tablets left the shelf, not half a pack

    def test_charge_description_names_the_unit(self):
        ph.receive_stock(self.manager, self.med, {"batch_number": "U1", "expiry_date": FUTURE, "packs": "1"})
        rx = self.rx(self.med, 2)
        record = self.dispense_checked(rx, 2)
        self.assertIn("priced per single unit", record.charge.description)
