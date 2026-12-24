"""Waiting to give: dispensed formulary prescriptions with no dose recorded as GIVEN by nursing. Read-only."""
from decimal import Decimal

from django.urls import reverse

from nursing import services as nursing
from nursing.services import prescriptions_waiting_to_give
from pharmacy import services as ph
from tests.test_clinical_modules import Base
from tests.test_pharmacy_step3 import FUTURE
from tests.test_ward_stay import LONG_REASON
from wards import services as w


class WaitingToGiveTests(Base):
    def setUp(self):
        super().setUp()
        self.ward = w.save_ward(self.admin, {"code": "MED", "name": "Medical"})
        self.bed = w.add_bed(self.admin, self.ward, {"label": "1"})
        bed_type = w.save_bed_type(self.admin, {"name": "General", "price": "1500.00"})
        w.set_bed_type(self.admin, self.bed, bed_type)
        self.consulting()
        self.med = self.medicine("PARA", price="10.00")
        self.stock(self.med, "B1", FUTURE, 50)

    def admit(self):
        return w.admit(self.doctor, self.enc, self.bed, {"admission_type": "EMERGENCY", "reason": LONG_REASON,
                                                         "diagnosis": "Pneumonia", "expected_discharge": ""})

    def test_dispensed_prescriptions_without_a_given_dose_are_counted(self):
        rx1 = self.rx(self.med, 5)
        rx2 = self.rx(self.med, 3)
        self.dispense_checked(rx1, 5)
        self.dispense_checked(rx2, 3)
        self.assertEqual(prescriptions_waiting_to_give().count(), 2)

    def test_undispensed_prescription_is_not_counted(self):
        self.rx(self.med, 5)
        self.assertEqual(prescriptions_waiting_to_give().count(), 0)

    def test_count_drops_when_a_dose_is_recorded_as_given(self):
        adm = self.admit()
        rx1 = self.rx(self.med, 5)
        rx2 = self.rx(self.med, 3)
        self.dispense_checked(rx1, 5)
        self.dispense_checked(rx2, 3)
        nursing.record_administration(self.nurse, adm, rx1, "GIVEN", dose_given="1 tab")
        self.assertEqual(prescriptions_waiting_to_give().count(), 1)
        self.assertNotIn(rx1, prescriptions_waiting_to_give())

    def test_a_refused_or_withheld_dose_does_not_clear_the_wait(self):
        adm = self.admit()
        rx = self.rx(self.med, 5)
        self.dispense_checked(rx, 5)
        nursing.record_administration(self.nurse, adm, rx, "REFUSED", reason="Patient declined")
        self.assertEqual(prescriptions_waiting_to_give().count(), 1)

    def test_stock_page_shows_the_count_in_header_and_tab(self):
        rx = self.rx(self.med, 5)
        self.dispense_checked(rx, 5)
        self.client.force_login(self.manager)
        response = self.client.get(reverse("pharmacy:stock"))
        self.assertEqual(response.context["waiting_count"], 1)
        self.assertContains(response, "Waiting to give")
        self.assertContains(response, 'id="waiting-count"')
        tab_counts = {key: count for key, _label, count in response.context["tabs"]}
        self.assertEqual(tab_counts["waiting"], 1)
        self.assertContains(response, self.enc.patient.hospital_number)
