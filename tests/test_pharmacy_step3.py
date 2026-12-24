from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from core.models import AuditEvent
from pharmacy import services as ph
from pharmacy.charts import stock_value_by_medicine
from pharmacy.models import StockUnit
from rules import Role
from tests.helpers import staff_member
from tests.test_clinical_modules import Base

FUTURE = (timezone.localdate() + timedelta(days=200)).isoformat()


class PharmacyStep3Tests(Base):
    def test_dispense_needs_two_checks_first(self):
        med = self.medicine("PARA")
        self.stock(med, "B1", FUTURE, 10)
        rx = self.rx(med, 2)
        with self.assertRaises(ValidationError):
            ph.dispense(self.pharmacist, rx, 1)
        ph.confirm_check(self.pharmacist, rx)
        with self.assertRaises(ValidationError):
            ph.dispense(self.pharmacist, rx, 1)

    def test_checks_must_be_by_the_same_pharmacist(self):
        med = self.medicine("PARA")
        rx = self.rx(med, 2)
        other = staff_member("pharm2@hospital.local", Role.PHARMACIST).user
        ph.confirm_check(self.pharmacist, rx)
        with self.assertRaises(ValidationError):
            ph.confirm_check(other, rx)

    def test_emergency_dispense_skips_payment_and_is_audited(self):
        med = self.medicine("PARA", price="10.00")
        self.stock(med, "B1", FUTURE, 10)
        rx = self.rx(med, 2)
        ph.confirm_check(self.pharmacist, rx)
        ph.confirm_check(self.pharmacist, rx)
        record = ph.dispense(self.pharmacist, rx, 2, emergency_reason="Arrest in progress, no time for billing")
        self.assertIsNone(record.charge)
        self.assertEqual(record.emergency_reason, "Arrest in progress, no time for billing")
        self.assertTrue(AuditEvent.objects.filter(action="pharmacy.emergency_dispense").exists())

    def test_interaction_blocks_until_override_reason(self):
        self.rx(self.medicine("ASA", generic_name="Aspirin"), 5)
        warfarin = self.medicine("WAR", generic_name="Warfarin")
        with self.assertRaises(ValidationError) as ctx:
            self.rx(warfarin, 5)
        self.assertIn("interaction", ctx.exception.messages[0].lower())
        ph.prescribe(self.doctor, self.enc, warfarin, {"dose": "5 mg", "frequency": "OD", "duration_days": "5",
                                                       "quantity": "5",
                                                       "interaction_override_reason": "INR monitored daily"})
        from pharmacy.models import Prescription
        self.assertEqual(Prescription.objects.filter(medicine=warfarin).get().interaction_override_reason,
                         "INR monitored daily")

    def test_adjustment_needs_a_different_approver(self):
        med = self.medicine("PARA")
        batch = self.stock(med, "B1", FUTURE, 5)
        adj = ph.request_adjustment(self.pharmacist, batch, "-2", "Broken pack")
        with self.assertRaises(PermissionDenied):
            ph.decide_adjustment(self.pharmacist, adj, True)
        ph.decide_adjustment(self.manager, adj, True)
        self.assertEqual(ph.on_hand(batch), 3)

    def test_manager_cannot_approve_their_own_request(self):
        med = self.medicine("PARA")
        batch = self.stock(med, "B1", FUTURE, 5)
        adj = ph.request_adjustment(self.manager, batch, "-2", "Count")
        with self.assertRaises(ValidationError):
            ph.decide_adjustment(self.manager, adj, True)
        self.assertEqual(ph.on_hand(batch), 5)

    def test_rejected_adjustment_changes_nothing(self):
        med = self.medicine("PARA")
        batch = self.stock(med, "B1", FUTURE, 5)
        adj = ph.request_adjustment(self.pharmacist, batch, "-2", "Count")
        ph.decide_adjustment(self.manager, adj, False, "Recount first")
        self.assertEqual(ph.on_hand(batch), 5)

    def test_only_the_pharmacy_manager_receives_stock(self):
        med = self.medicine("PARA")
        with self.assertRaises(PermissionDenied):
            ph.receive_stock(self.pharmacist, med, {"batch_number": "X", "expiry_date": FUTURE, "quantity": "5"})

    def test_packs_convert_to_single_units(self):
        med = self.medicine("PARA")
        unit = StockUnit.objects.create(name="Pack of 10", units_per_pack=10)
        med.stock_unit = unit
        med.save()
        batch = ph.receive_stock(self.manager, med, {"batch_number": "P1", "expiry_date": FUTURE, "packs": "3",
                                                   "serials": "P1-A, P1-B, P1-C"})
        self.assertEqual(ph.on_hand(batch), 30)

    def test_stock_value_chart_uses_price_and_stock(self):
        med = self.medicine("PARA", price="10.00")
        self.stock(med, "B1", FUTURE, 4)
        data = stock_value_by_medicine()
        self.assertEqual(data["data"]["datasets"][0]["data"], [40.0])
        self.assertEqual(data["data"]["datasets"][0]["label"], "Stock value")
