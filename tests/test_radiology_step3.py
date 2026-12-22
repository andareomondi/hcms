from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from billing import services as b
from billing.models import PriceItem
from notifications.models import Notification
from radiology import services as rd
from radiology.charts import BUILDERS as RAD_BUILDERS
from radiology.models import ImagingOrder, ImagingProcedure, ImagingStudy
from tests.test_clinical_modules import Base


class RadiologyStep3Tests(Base):
    def setUp(self):
        super().setUp()
        price = PriceItem.objects.create(code="US_ABD", name="Abdominal ultrasound", amount=Decimal("2500"))
        self.us = ImagingProcedure.objects.create(code="US_ABD", name="Abdominal ultrasound", modality="US",
                                                  price_item=price, uses_contrast=False)

    def order(self):
        return rd.order_imaging(self.doctor, self.enc, self.us, {"indication": "Right upper quadrant pain"})

    def owe(self):
        b.approve_charges(self.billing_officer, self.enc)

    def pay_all(self):
        b.approve_charges(self.billing_officer, self.enc)
        if b.balance(self.enc) > 0:
            b.record_payment(self.billing_officer, self.enc, amount=str(b.balance(self.enc)), method="CASH")

    def test_unpaid_visit_blocks_the_scan_until_paid_or_credit_approved(self):
        order = self.order()
        self.owe()
        with self.assertRaises(rd.RadiologyError):
            rd.arrive(self.radiologist, order)
        rd.approve_credit(self.billing_officer, order, "Insured, claim pending")
        rd.arrive(self.radiologist, order)
        order.refresh_from_db()
        self.assertEqual(order.status, "ARRIVED")

    def test_credit_needs_a_reason_and_billing_rights(self):
        order = self.order()
        with self.assertRaises(ValidationError):
            rd.approve_credit(self.billing_officer, order, " ")
        with self.assertRaises(PermissionDenied):
            rd.approve_credit(self.radiologist, order, "Please")

    def test_cancel_needs_a_reason_and_only_before_the_scan(self):
        order = self.order()
        with self.assertRaises(ValidationError):
            rd.cancel_order(self.doctor, order, "")
        rd.cancel_order(self.doctor, order, "Patient went home")
        order.refresh_from_db()
        self.assertEqual(order.status, "CANCELLED")
        self.assertEqual(order.cancel_reason, "Patient went home")

    def test_cancel_refused_when_the_charge_is_already_approved(self):
        order = self.order()
        self.owe()
        with self.assertRaises(rd.RadiologyError):
            rd.cancel_order(self.doctor, order, "Changed mind")

    def test_study_reference_must_have_no_spaces(self):
        self.pay_all()
        order = self.order()
        self.pay_all()
        rd.arrive(self.radiologist, order)
        with self.assertRaises(ValidationError):
            rd.add_study(self.radiologist, order, "1.2.3 4.5")
        study = rd.add_study(self.radiologist, order, "1.2.840.113619.2.55")
        self.assertIsInstance(study, ImagingStudy)
        self.assertEqual(study.modality, "US")

    def test_study_refused_before_the_scan_starts(self):
        self.pay_all()
        order = self.order()
        with self.assertRaises(rd.RadiologyError):
            rd.add_study(self.radiologist, order, "1.2.3")

    def test_unreported_scan_alerts_once_after_four_hours(self):
        self.pay_all()
        order = self.order()
        self.pay_all()
        rd.arrive(self.radiologist, order)
        rd.perform(self.radiologist, order)
        ImagingOrder.objects.filter(pk=order.pk).update(performed_at=timezone.now() - timedelta(hours=5))
        self.assertEqual(rd.unreported_alerts(), 1)
        self.assertEqual(rd.unreported_alerts(), 0)
        order.refresh_from_db()
        self.assertIsNotNone(order.unreported_alerted_at)

    def test_recent_scan_does_not_alert(self):
        self.pay_all()
        order = self.order()
        self.pay_all()
        rd.arrive(self.radiologist, order)
        rd.perform(self.radiologist, order)
        self.assertEqual(rd.unreported_alerts(), 0)

    def test_new_charts_build(self):
        for key in ("backlog_by_modality", "cancellations_by_modality", "turnaround_hours_by_modality"):
            self.assertIn("datasets", RAD_BUILDERS[key]()["data"])
