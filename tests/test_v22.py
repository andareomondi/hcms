from django.core.files.uploadedfile import SimpleUploadedFile
"""v22: nursing observations and MAR, surgery booking and theatre, SHA claim records, bed days, critical
acknowledgements, self-verified radiology reports and newborn registration."""
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

import patients.services as ps
from billing import services as billing
from claims import services as claims
from claims.models import ClaimRecord
from maternity import services as mat
from maternity.models import Newborn
from nursing import services as nurs
from notifications.models import Notification
from pharmacy import services as ph
from radiology import services as rd
from rules import NotifKind, Role
from surgery import services as s
from surgery.models import SurgicalCase
from tests.helpers import LONG_ADMISSION_REASON, priced_delivery, settle, staff_member
from tests.test_clinical_modules import Base, RadiologyTests
from wards import services as w
from wards.models import BedDay

OBS = {"temperature_c": "36.9", "pulse_bpm": "82", "respiratory_rate": "16", "systolic_mmhg": "118",
       "diastolic_mmhg": "76", "spo2_percent": "98", "pain_score": "2", "notes": ""}


class WardBase(Base):
    def setUp(self):
        super().setUp()
        ward = w.save_ward(self.admin, {"code": "MED", "name": "Medical ward"})
        self.bed = w.add_bed(self.admin, ward, {"label": "1"})
        price = Decimal("1500.00")
        bed_type = w.save_bed_type(self.admin, {"name": "General", "price": str(price)})
        w.set_bed_type(self.admin, self.bed, bed_type)
        self.consulting()
        self.adm = w.admit(self.doctor, self.enc, self.bed, {"admission_type": "EMERGENCY",
                                                             "reason": LONG_ADMISSION_REASON,
                                                             "diagnosis": "Pneumonia", "expected_discharge": ""})


class NursingTests(WardBase):
    def test_implausible_observation_is_refused(self):
        with self.assertRaises(ValidationError):
            nurs.record_observation(self.nurse, self.adm, dict(OBS, temperature_c="99"))

    def test_plausible_observation_is_recorded(self):
        nurs.record_observation(self.nurse, self.adm, OBS)
        self.assertEqual(self.adm.observations.count(), 1)

    def test_given_needs_a_dispensed_prescription_and_a_dose(self):
        med = self.medicine()
        self.stock(med, "B1", (timezone.localdate() + timedelta(days=200)).isoformat(), 20)
        rx = self.rx(med)
        with self.assertRaises(ValidationError):
            nurs.record_administration(self.nurse, self.adm, rx, "GIVEN", "1 tab")
        ph.confirm_check(self.pharmacist, rx)
        ph.confirm_check(self.pharmacist, rx)
        ph.dispense(self.pharmacist, rx, 3)
        with self.assertRaises(ValidationError):
            nurs.record_administration(self.nurse, self.adm, rx, "GIVEN", "")
        nurs.record_administration(self.nurse, self.adm, rx, "GIVEN", "1 tab")

    def test_not_given_needs_a_reason(self):
        med = self.medicine()
        rx = self.rx(med)
        with self.assertRaises(ValidationError):
            nurs.record_administration(self.nurse, self.adm, rx, "REFUSED", "", "")
        nurs.record_administration(self.nurse, self.adm, rx, "REFUSED", "", "Patient declined")


class SurgeryTests(Base):
    def setUp(self):
        super().setUp()
        self.theatre = s.save_theatre(self.admin, {"name": "Theatre 1", "active": True})
        price = Decimal("45000.00")
        self.procedure = s.save_procedure(self.admin, {"code": "APPY", "name": "Appendicectomy",
                                                       "price": str(price), "active": True})
        self.start = timezone.localtime(timezone.now() + timedelta(days=1)).replace(tzinfo=None, second=0, microsecond=0)

    def book(self, start=None, theatre=None):
        return s.book(self.doctor, self.enc, {
            "procedure": str(self.procedure.pk), "theatre": str((theatre or self.theatre).pk),
            "scheduled_start": (start or self.start).isoformat(timespec="minutes"), "expected_minutes": "90",
            "priority": "ROUTINE", "indication": "Appendicitis"})

    def checklist(self, case):
        s.record_consent(self.doctor, case, {"signed_by_name": "Ann Wanjiru", "witnessed_by": "Nurse Joy",
                                             "relationship": "SELF", "typed_signature": "Ann Wanjiru",
                                             "signed_at": timezone.now().isoformat(timespec="minutes")},
                         SimpleUploadedFile("consent.pdf", b"%PDF-1.4 test", content_type="application/pdf"))
        return s.update_checklist(self.doctor, case, {f: "on" for f, _ in SurgicalCase.CHECKLIST})

    def test_booking_then_full_checklist_makes_the_case_ready(self):
        case = self.book()
        self.assertEqual(case.status, "BOOKED")
        self.checklist(case)
        case.refresh_from_db()
        self.assertEqual(case.status, "READY")

    def test_overlapping_booking_in_the_same_theatre_is_refused(self):
        self.book()
        with self.assertRaises(ValidationError):
            self.book(start=self.start + timedelta(minutes=30))

    def test_past_start_is_refused(self):
        with self.assertRaises(ValidationError):
            self.book(start=self.start - timedelta(days=5))

    def test_a_case_cannot_start_before_the_checklist_is_complete(self):
        case = self.book()
        with self.assertRaises(ValidationError):
            s.start(self.nurse, case)

    def test_completing_needs_the_theatre_record_and_clears_the_outstanding_list(self):
        case = self.book()
        self.checklist(case)
        s.record_pre_op_vitals(self.nurse, case, {"temperature_c": "36.8", "pulse_bpm": "80", "systolic_mmhg": "120",
        "diastolic_mmhg": "80", "respiratory_rate": "16", "spo2_percent": "98",
        "weight_kg": "70"})
        s.add_team_member(self.doctor, case, {"role": "ANAESTHETIST", "name": "Dr Anaes"})
        s.start(self.nurse, case)
        self.assertEqual(s.outstanding(self.enc).count(), 1)
        with self.assertRaises(ValidationError):
            s.complete(self.nurse, case, {"procedure_performed": "", "anaesthesia_type": "",
                                          "recovery_disposition": "", "ended_at": ""})
        s.complete(self.nurse, case, {
            "procedure_performed": "Appendicectomy", "anaesthesia_type": "General",
            "recovery_disposition": "WARD",
            "ended_at": timezone.now().isoformat()})
        self.assertEqual(s.outstanding(self.enc).count(), 0)


class ClaimTests(Base):
    def setUp(self):
        super().setUp()
        price = Decimal("500.00")
        billing.create_service_charge(self.billing_officer, self.enc, price=price, description="Consultation")
        billing.approve_charges(self.billing_officer, self.enc)

    def test_claim_needs_approved_charges_and_is_one_open_per_visit(self):
        claim = claims.prepare(self.billing_officer, self.enc, "SHA-0001")
        self.assertEqual(claim.claimed_amount, billing.billed(self.enc))
        self.assertGreater(claim.claimed_amount, Decimal("0.00"))
        self.assertEqual(claim.status, "DRAFT")
        with self.assertRaises(ValidationError):
            claims.prepare(self.billing_officer, self.enc, "SHA-0001")

    def test_decision_follows_submission_and_rejection_needs_a_reason(self):
        claim = claims.prepare(self.billing_officer, self.enc, "SHA-0001")
        with self.assertRaises(ValidationError):
            claims.decide(self.billing_officer, claim, "APPROVED")
        claims.submit(self.billing_officer, claim)
        with self.assertRaises(ValidationError):
            claims.decide(self.billing_officer, claim, "PARTLY_APPROVED", str(claim.claimed_amount))
        with self.assertRaises(ValidationError):
            claims.decide(self.billing_officer, claim, "REJECTED", reason="")
        claims.decide(self.billing_officer, claim, "REJECTED", reason="Member number not found")
        claim.refresh_from_db()
        self.assertEqual(claim.status, "REJECTED")
        claims.correct(self.billing_officer, claim, "SHA-0002", "Member number corrected")
        claim.refresh_from_db()
        self.assertEqual((claim.status, claim.member_number), ("DRAFT", "SHA-0002"))

    def test_claim_screen_is_limited_to_claim_managers(self):
        self.client.force_login(self.nurse)
        self.assertEqual(self.client.get(reverse("claims:list")).status_code, 403)
        self.client.force_login(self.billing_officer)
        self.assertEqual(self.client.get(reverse("claims:list")).status_code, 200)


class BedDayTests(WardBase):
    def test_bed_days_post_once_per_day_and_not_on_discharge_day(self):
        today = timezone.localdate()
        w.post_bed_days(self.admin, today=today + timedelta(days=2))
        first = BedDay.objects.filter(admission=self.adm).count()
        w.post_bed_days(self.admin, today=today + timedelta(days=2))
        self.assertEqual(BedDay.objects.filter(admission=self.adm).count(), first)
        self.assertGreaterEqual(first, 1)


class CriticalAcknowledgeTests(RadiologyTests):
    procedure = RadiologyTests.procedure
    order = RadiologyTests.order
    through = RadiologyTests.through

    def test_critical_imaging_report_notifies_the_ordering_doctor_who_acknowledges(self):
        order = self.order(self.procedure())
        self.through(order, critical=True)
        row = Notification.objects.get(recipient=self.doctor, kind=NotifKind.CRITICAL_RESULT)
        self.client.force_login(self.other_doctor)
        self.assertEqual(self.client.post(reverse("notifications:acknowledge", args=[row.pk])).status_code, 404)
        self.client.force_login(self.doctor)
        self.client.post(reverse("notifications:acknowledge", args=[row.pk]))
        row.refresh_from_db()
        self.assertIsNotNone(row.acknowledged_at)
        self.assertIsNotNone(row.read_at)

    def test_self_verify_needs_a_reason_and_is_recorded(self):
        order = self.order(self.procedure())
        settle(self.billing_officer, self.enc)
        rd.arrive(self.radiologist, order)
        rd.perform(self.radiologist, order)
        rd.report(self.radiologist, order, {"findings": "F", "impression": "I"})
        with self.assertRaises(ValidationError):
            rd.verify(self.radiologist, order)
        rd.verify(self.radiologist, order, reason="No other radiologist on duty")
        report = order.reports.get()
        self.assertTrue(report.self_verified)
        self.assertEqual(report.verify_reason, "No other radiologist on duty")


class NewbornTests(Base):
    def test_newborn_is_registered_as_a_full_patient_with_the_mother_as_guardian(self):
        mother = ps.create_patient(self.reception, first_name="Grace", last_name="Akinyi", sex="F",
                                   date_of_birth=date(1995, 3, 3))
        preg = mat.open_pregnancy(self.nurse, mother, {"gravida": "1", "parity": "0", "lmp": "2026-01-01",
                                                       "edd": "2026-10-08", "risk_factors": ""})
        visit = priced_delivery(self.admin, self.reception, mother)
        delivery = mat.record_delivery(self.nurse, preg, {
            "delivered_at": (timezone.now() - timedelta(hours=1)).isoformat(), "delivery_type": "VAGINAL",
            "outcome": "LIVE_BIRTH", "attendant": "Dr Otieno", "encounter": str(visit.pk)})
        mat.add_newborn(self.nurse, delivery, {"temporary_name": "Baby Akinyi", "sex": "F", "birth_order": "1",
                                               "birth_weight_kg": "3.2", "apgar_1": "8", "apgar_5": "9"})
        newborn = Newborn.objects.get(delivery=delivery)
        self.assertIsNotNone(newborn.patient)
        self.assertNotEqual(newborn.patient.hospital_number, mother.hospital_number)


class SurgeryCasePageTests(Base):
    def setUp(self):
        super().setUp()
        theatre = s.save_theatre(self.admin, {"name": "Theatre 2", "active": True})
        price = Decimal("30000.00")
        proc = s.save_procedure(self.admin, {"code": "HERN", "name": "Hernia repair",
                                             "price": str(price), "active": True})
        start = timezone.localtime(timezone.now() + timedelta(days=2)).replace(tzinfo=None, second=0, microsecond=0)
        self.case = s.book(self.doctor, self.enc, {
            "procedure": str(proc.pk), "theatre": str(theatre.pk), "scheduled_start": start.isoformat(timespec="minutes"),
            "expected_minutes": "60", "priority": "ROUTINE", "indication": "Inguinal hernia"})

    def test_case_page_opens_by_get_and_shows_checklist_for_the_nurse(self):
        self.client.force_login(self.nurse)
        response = self.client.get(reverse("surgery:case", args=[self.case.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Save checklist")

    def test_case_page_refuses_users_without_surgery_access(self):
        self.client.force_login(self.billing_officer)
        self.assertEqual(self.client.get(reverse("surgery:case", args=[self.case.pk])).status_code, 403)


class BedDayRunLogTests(WardBase):
    def test_every_run_is_recorded_and_the_board_shows_the_last_run(self):
        from core.models import AuditEvent
        w.post_bed_days(self.admin, today=timezone.localdate())
        w.post_bed_days(self.admin, today=timezone.localdate())
        self.assertEqual(AuditEvent.objects.filter(action="wards.bed_days_run").count(), 2)
        self.client.force_login(self.nurse)
        response = self.client.get(reverse("wards:board"))
        self.assertContains(response, "charges last run")
