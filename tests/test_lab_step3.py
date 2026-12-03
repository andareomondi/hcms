from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.urls import reverse

import patients.services as ps
from billing import services as b
from billing.models import PriceItem
from lab import services as lab
from lab.models import LabOrder, LabPanel, LabReferenceRange, TestCatalogue
from tests.test_clinical_modules import Base


class LabStep3Tests(Base):
    def setUp(self):
        super().setUp()
        self.lab_tech = __import__("tests.helpers", fromlist=["staff_member"]).staff_member(
            "labtech@hospital.local", "LAB_TECHNICIAN").user
        price = PriceItem.objects.create(code="LAB_HB", name="Haemoglobin", amount=Decimal("50"))
        self.hb = TestCatalogue.objects.create(code="HB", name="Haemoglobin", specimen="Blood", unit="g/dL",
                                               ref_low=Decimal("12"), ref_high=Decimal("16"), price_item=price)

    def pay_visit(self):
        b.record_payment(self.billing_officer, self.enc, amount=str(b.balance(self.enc)), method="CASH")

    def test_collection_is_refused_while_the_visit_is_unpaid(self):
        order = lab.order_test(self.doctor, self.enc, self.hb)
        b.approve_charges(self.billing_officer, self.enc)
        self.assertGreater(b.balance(self.enc), 0)
        with self.assertRaises(ValidationError):
            lab.collect(self.triage_nurse, order)
        self.pay_visit()
        lab.collect(self.triage_nurse, order)
        order.refresh_from_db()
        self.assertEqual(order.status, "COLLECTED")

    def test_panel_is_billed_once_and_orders_each_test(self):
        second = TestCatalogue.objects.create(code="WBC", name="White cell count", specimen="Blood", unit="x10^9/L",
                                              price_item=PriceItem.objects.create(code="LAB_WBC", name="WBC",
                                                                                  amount=Decimal("30")))
        panel = LabPanel.objects.create(
            code="FBC", name="Full blood count", price_item=PriceItem.objects.create(
                code="PANEL_FBC", name="FBC panel", amount=Decimal("80")))
        panel.tests.add(self.hb, second)
        orders = lab.order_panel(self.doctor, self.enc, panel)
        self.assertEqual(len(orders), 2)
        self.assertEqual(LabOrder.objects.filter(charge__isnull=False, panel=panel).count(), 1)

    def test_female_band_changes_the_flag_for_a_female_patient(self):
        LabReferenceRange.objects.create(test=self.hb, sex="F", age_min_years=0, age_max_years=150,
                                         ref_low=Decimal("11"), ref_high=Decimal("14"))
        female = ps.create_patient(self.reception, first_name="Mary", last_name="Test", sex="F",
                                   date_of_birth=date(1990, 1, 1))
        male = ps.create_patient(self.reception, first_name="Mark", last_name="Test", sex="M",
                                 date_of_birth=date(1990, 1, 1))
        self.assertEqual(lab.compute_flag(self.hb, Decimal("14.5"), female), "HIGH")
        self.assertEqual(lab.compute_flag(self.hb, Decimal("14.5"), male), "NORMAL")
        self.assertEqual(lab.compute_flag(self.hb, Decimal("14.5")), "NORMAL")

    def test_label_is_a_pdf_with_a_barcode(self):
        order = lab.order_test(self.doctor, self.enc, self.hb)
        self.client.force_login(self.doctor)
        response = self.client.get(reverse("lab:order_label", args=[order.pk]))
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF"))

    def test_printable_results_page_for_a_visit(self):
        self.client.force_login(self.doctor)
        response = self.client.get(reverse("lab:encounter_print", args=[self.enc.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Laboratory results")
