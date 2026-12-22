"""Ward and bed management restored to the legacy rules: transitions, two-step discharge with self-approval token,
billing block, bed history and occupancy log."""
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from billing import services as billing
from billing.models import PriceItem
from clocking.models import ShiftSession
from rules import Role
from tests.helpers import LONG_ADMISSION_REASON, settle, staff_member
from tests.test_clinical_modules import Base
from wards import services as w
from wards.models import Admission, BedStatusLog

DISCHARGE = {"discharge_summary": "Improved", "discharge_destination": "Home", "follow_up": ""}


class WardRulesTests(Base):
    def setUp(self):
        super().setUp()
        self.ward = w.save_ward(self.admin, {"code": "MED", "name": "Medical"})
        self.bed = w.add_bed(self.admin, self.ward, {"label": "1"})
        price = PriceItem.objects.create(code="BED_W23", name="Bed day", amount=Decimal("1500.00"))
        bt = w.save_bed_type(self.admin, {"name": "General", "price_item": str(price.pk)})
        w.set_bed_type(self.admin, self.bed, bt)
        self.other_doctor = staff_member("other.doctor@hospital.local", Role.DOCTOR).user
        ShiftSession.objects.create(staff=self.other_doctor.staff_profile, role=Role.DOCTOR, status="OPEN")

    def admit(self):
        self.consulting()
        return w.admit(self.doctor, self.enc, self.bed, {"admission_type": "EMERGENCY",
                                                         "reason": LONG_ADMISSION_REASON,
                                                         "diagnosis": "Pneumonia", "expected_discharge": ""})

    def test_cleaning_is_only_reached_from_out_of_service_and_signed_off_to_vacant(self):
        with self.assertRaises(ValidationError):
            w.set_bed_status(self.nurse, self.bed, "CLEANING")
        w.set_bed_status(self.nurse, self.bed, "OUT_OF_SERVICE", "Drain repair")
        self.bed.refresh_from_db()
        w.set_bed_status(self.nurse, self.bed, "CLEANING")
        self.bed.refresh_from_db()
        w.set_bed_status(self.nurse, self.bed, "VACANT")
        self.bed.refresh_from_db()
        self.assertEqual(self.bed.status, "VACANT")

    def test_every_manual_change_is_logged_with_actor_and_reason(self):
        w.set_bed_status(self.nurse, self.bed, "ISOLATED", "Suspected TB")
        log = BedStatusLog.objects.filter(bed=self.bed).latest("changed_at")
        self.assertEqual((log.from_status, log.to_status, log.reason, log.actor), ("VACANT", "ISOLATED", "Suspected TB", self.nurse))

    def test_discharge_request_keeps_bed_occupied_until_a_doctor_approves(self):
        adm = self.admit()
        w.request_discharge(self.nurse, adm)
        adm.refresh_from_db()
        self.bed.refresh_from_db()
        self.assertEqual((adm.status, self.bed.status), ("DISCHARGE_REQUESTED", "OCCUPIED"))
        with self.assertRaises(ValidationError):
            w.request_discharge(self.nurse, adm)

    def test_a_different_doctor_approves_directly_and_the_bed_is_cleaned(self):
        adm = self.admit()
        w.request_discharge(self.nurse, adm)
        settle(self.billing_officer, self.enc)
        w.approve_discharge(self.other_doctor, adm, DISCHARGE)
        adm.refresh_from_db()
        self.bed.refresh_from_db()
        self.assertEqual((adm.status, self.bed.status), ("DISCHARGED", "CLEANING"))

    def test_admitting_doctor_must_confirm_with_a_token_before_discharge(self):
        adm = self.admit()
        w.request_discharge(self.nurse, adm)
        with self.assertRaises(w.DischargeConfirmationRequired) as ctx:
            settle(self.billing_officer, self.enc)
            w.approve_discharge(self.doctor, adm, DISCHARGE)
        adm.refresh_from_db()
        self.assertEqual(adm.status, "DISCHARGE_REQUESTED")
        settle(self.billing_officer, self.enc)
        w.approve_discharge(self.doctor, adm, DISCHARGE, ctx.exception.token)
        adm.refresh_from_db()
        self.assertEqual(adm.status, "DISCHARGED")

    def test_expired_or_wrong_confirmation_token_is_refused(self):
        adm = self.admit()
        w.request_discharge(self.nurse, adm)
        with self.assertRaises(w.DischargeConfirmationRequired):
            settle(self.billing_officer, self.enc)
            w.approve_discharge(self.doctor, adm, DISCHARGE)
        adm.refresh_from_db()
        adm.discharge_confirm_expires = timezone.now() - timedelta(minutes=1)
        adm.save(update_fields=["discharge_confirm_expires"])
        with self.assertRaises(w.DischargeConfirmationRequired):
            settle(self.billing_officer, self.enc)
            w.approve_discharge(self.doctor, adm, DISCHARGE, adm.discharge_confirm_token)
        with self.assertRaises(w.DischargeConfirmationRequired):
            settle(self.billing_officer, self.enc)
            w.approve_discharge(self.doctor, adm, DISCHARGE, "wrong-token")

    def test_unpaid_balance_blocks_discharge(self):
        adm = self.admit()
        price = PriceItem.objects.create(code="CONS_W23", name="Consultation", amount=Decimal("800.00"))
        billing.create_service_charge(self.billing_officer, adm.billing_encounter, price_item=price, description="Consult")
        billing.approve_charges(self.billing_officer, adm.billing_encounter)
        w.request_discharge(self.nurse, adm)
        with self.assertRaises(ValidationError):
            w.approve_discharge(self.other_doctor, adm, DISCHARGE)
        adm.refresh_from_db()
        self.assertEqual(adm.status, "DISCHARGE_REQUESTED")

    def test_bed_history_and_occupancy_pages_render_with_filters(self):
        adm = self.admit()
        self.client.force_login(self.nurse)
        history = self.client.get(reverse("wards:bed_history", args=[self.bed.pk]))
        self.assertEqual(history.status_code, 200)
        self.assertContains(history, "Stays in this bed")
        occ = self.client.get(reverse("wards:occupancy"), {"ward": str(self.ward.pk)})
        self.assertContains(occ, adm.patient.hospital_number)
        bad = self.client.get(reverse("wards:occupancy"), {"date": "not-a-day"})
        self.assertContains(bad, "Use a date in the format YYYY-MM-DD.")

    def test_board_offers_request_then_approval_by_role(self):
        self.admit()
        self.client.force_login(self.nurse)
        self.assertContains(self.client.get(reverse("wards:board")), "Request discharge")
        w.request_discharge(self.nurse, Admission.objects.get(bed=self.bed, status__in=Admission.ACTIVE))
        self.client.force_login(self.doctor)
        self.assertContains(self.client.get(reverse("wards:board")), "Approve discharge")
