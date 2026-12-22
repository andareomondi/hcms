"""Pharmacy, radiology, wards and admissions, and maternity: rules, permissions and screens."""
from datetime import date, datetime, timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

import patients.services as ps
from billing import services as billing
from billing.models import PriceItem
from clocking.models import ShiftSession
from doctors_portal import services as d
from maternity import services as mat
from maternity.models import Delivery, Newborn, Pregnancy
from pharmacy import services as ph
from pharmacy.models import Dispense, Medicine, Prescription, StockBatch
from radiology import services as rd
from radiology.models import ImagingOrder, ImagingProcedure
from rules import Role
from tests.helpers import LONG_ADMISSION_REASON, priced_delivery, settle, staff_member
from triage import services as t
from triage.models import QueueEntry
from wards import services as w
from wards.models import Admission, Bed, BedStatusLog, Ward

VITALS = {"temperature_c": "36.8", "pulse_bpm": "80", "systolic_mmhg": "120", "diastolic_mmhg": "80",
          "respiratory_rate": "16", "spo2_percent": "98"}
FUTURE = (timezone.localdate() + timedelta(days=400)).isoformat()


class Base(TestCase):
    def setUp(self):
        self.reception = staff_member("rec@hospital.local", Role.RECEPTION).user
        self.nurse = staff_member("nurse@hospital.local", Role.NURSE).user
        self.triage_nurse = staff_member("tnurse@hospital.local", Role.TRIAGE_NURSE).user
        self.doctor = staff_member("doc@hospital.local", Role.DOCTOR).user
        self.other_doctor = staff_member("doc2@hospital.local", Role.DOCTOR).user
        self.pharmacist = staff_member("pharm@hospital.local", Role.PHARMACIST).user
        self.manager = staff_member("mgr@hospital.local", Role.PHARMACY_MANAGER).user
        self.radiologist = staff_member("rad@hospital.local", Role.RADIOLOGIST).user
        self.radiologist2 = staff_member("rad2@hospital.local", Role.RADIOLOGIST).user
        self.admin = staff_member("adm@hospital.local", Role.ADMIN).user
        self.billing_officer = staff_member("bill@hospital.local", Role.BILLING).user
        for doc in (self.doctor, self.other_doctor):
            ShiftSession.objects.create(staff=doc.staff_profile, role=Role.DOCTOR, status="OPEN")
        self.patient = ps.create_patient(self.reception, first_name="Ann", last_name="Wanjiru", sex="F",
                                         date_of_birth=date(1990, 1, 1))
        self.enc = t.open_encounter(self.reception, self.patient, encounter_type="EMERGENCY", chief_complaint="Pain")
        t.record_triage(self.triage_nurse, self.enc, dict(VITALS, priority="2", doctor=str(self.doctor.pk)))
        self.entry = None

    def consulting(self):
        entry = QueueEntry.objects.get(encounter=self.enc)
        if entry.status == "IN_CONSULTATION":
            return entry
        t.call_next(self.doctor, self.doctor)
        return QueueEntry.objects.get(encounter=self.enc)

    def medicine(self, code="PARA", price="10.00", **over):
        price_item = PriceItem.objects.create(code=f"MED_{code}", name=f"Medicine {code}",
                                              amount=Decimal(price))
        data = {"code": code, "generic_name": "Paracetamol", "strength": "500mg", "form": "Tablet",
                "unit": "tablet", "price_item": str(price_item.pk), "active": True, "reorder_level": "5"}
        data.update(over)
        return ph.save_medicine(self.pharmacist, data)

    def stock(self, medicine, batch, expiry, qty):
        return ph.receive_stock(self.manager, medicine,
                                {"batch_number": batch, "expiry_date": expiry, "quantity": str(qty)})

    def dispense_checked(self, rx, quantity, **kwargs):
        ph.confirm_check(self.pharmacist, rx)
        ph.confirm_check(self.pharmacist, rx)
        return ph.dispense(self.pharmacist, rx, quantity, **kwargs)

    def adjust(self, batch, change, reason):
        adj = ph.request_adjustment(self.pharmacist, batch, change, reason)
        return ph.decide_adjustment(self.manager, adj, True)

    def rx(self, medicine, qty=10):
        return ph.prescribe(self.doctor, self.enc, medicine,
                            {"dose": "1 tab", "frequency": "TDS", "duration_days": "3", "quantity": str(qty)})


# ---------------------------------------------------------------- Pharmacy
class PharmacyTests(Base):
    def test_dispense_takes_the_earliest_expiring_unexpired_batch(self):
        med = self.medicine()
        later = self.stock(med, "B-LATE", (timezone.localdate() + timedelta(days=300)).isoformat(), 20)
        early = self.stock(med, "B-EARLY", (timezone.localdate() + timedelta(days=60)).isoformat(), 20)
        record = self.dispense_checked(self.rx(med, 5), 5)
        self.assertEqual(record.batch, early)
        self.assertEqual(ph.on_hand(early), 15)
        self.assertEqual(ph.on_hand(later), 20)

    def test_expired_batches_are_never_dispensed(self):
        med = self.medicine()
        expired = StockBatch.objects.create(medicine=med, batch_number="OLD", expiry_date=date(2020, 1, 1),
                                            received_by=self.pharmacist)
        ph.StockMovement.objects.create(batch=expired, kind="RECEIPT", quantity=50, actor=self.pharmacist)
        self.stock(med, "NEW", FUTURE, 10)
        record = self.dispense_checked(self.rx(med, 3), 3)
        self.assertEqual(record.batch.batch_number, "NEW")

    def test_dispensing_more_than_stock_is_refused_and_stock_stays_put(self):
        med = self.medicine()
        batch = self.stock(med, "B1", FUTURE, 4)
        with self.assertRaises(ValidationError):
            self.dispense_checked(self.rx(med, 10), 10)
        self.assertEqual(ph.on_hand(batch), 4)

    def test_adjustment_below_zero_is_refused(self):
        med = self.medicine()
        batch = self.stock(med, "B1", FUTURE, 3)
        with self.assertRaises(ValidationError):
            ph.request_adjustment(self.pharmacist, batch, "-4", "Count")
        self.adjust(batch, "-3", "Breakage")
        self.assertEqual(ph.on_hand(batch), 0)

    def test_dispense_is_billed_as_provisional_charge_for_the_quantity(self):
        med = self.medicine(price="10.00")
        self.stock(med, "B1", FUTURE, 30)
        before = billing.billed(self.enc)
        record = self.dispense_checked(self.rx(med, 6), 6)
        self.assertEqual(record.charge.status, "PROVISIONAL")
        self.assertEqual(record.charge.amount, Decimal("60.00"))
        self.assertEqual(billing.billed(self.enc), before)
        billing.approve_charge(self.admin, record.charge)
        self.assertEqual(billing.billed(self.enc) - before, Decimal("60.00"))

    def test_partial_then_full_dispense_updates_status(self):
        med = self.medicine()
        self.stock(med, "B1", FUTURE, 30)
        rx = self.rx(med, 10)
        self.dispense_checked(rx, 4)
        rx.refresh_from_db()
        self.assertEqual(rx.status, "PARTIAL")
        self.dispense_checked(rx, 6)
        rx.refresh_from_db()
        self.assertEqual(rx.status, "DISPENSED")
        with self.assertRaises(ValidationError):
            self.dispense_checked(rx, 1)

    def test_unpriced_medicine_cannot_be_dispensed(self):
        med = self.medicine()
        self.stock(med, "B1", FUTURE, 10)
        med.price_item = None
        med.save()
        with self.assertRaises(ValidationError):
            self.dispense_checked(self.rx(med, 2), 2)

    def test_roles_for_prescribing_and_dispensing(self):
        med = self.medicine()
        self.stock(med, "B1", FUTURE, 10)
        with self.assertRaises(PermissionDenied):
            ph.prescribe(self.pharmacist, self.enc, med, {"dose": "1", "frequency": "OD", "duration_days": "1",
                                                          "quantity": "1"})
        with self.assertRaises(PermissionDenied):
            ph.dispense(self.doctor, self.rx(med, 1), 1)
        with self.assertRaises(PermissionDenied):
            ph.receive_stock(self.doctor, med, {"batch_number": "X", "expiry_date": FUTURE, "quantity": "1"})

    def test_receipt_refuses_past_expiry_and_changed_expiry_on_existing_batch(self):
        med = self.medicine()
        with self.assertRaises(ValidationError):
            self.stock(med, "B1", "2020-01-01", 5)
        self.stock(med, "B1", FUTURE, 5)
        with self.assertRaises(ValidationError):
            self.stock(med, "B1", (timezone.localdate() + timedelta(days=500)).isoformat(), 5)

    def test_prescriber_cancels_only_with_nothing_dispensed(self):
        med = self.medicine()
        self.stock(med, "B1", FUTURE, 10)
        rx = self.rx(med, 2)
        ph.cancel_prescription(self.doctor, rx, "Changed plan")
        rx.refresh_from_db()
        self.assertEqual(rx.status, "CANCELLED")
        rx2 = self.rx(med, 2)
        self.dispense_checked(rx2, 1)
        with self.assertRaises(ValidationError):
            ph.cancel_prescription(self.doctor, rx2, "Too late")

    def test_pharmacy_pages_respect_roles(self):
        self.client.force_login(self.pharmacist)
        self.assertEqual(self.client.get(reverse("pharmacy:worklist")).status_code, 200)
        self.assertEqual(self.client.get(reverse("pharmacy:stock")).status_code, 200)
        self.client.force_login(self.doctor)
        self.assertEqual(self.client.get(reverse("pharmacy:worklist")).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("pharmacy:stock")).status_code, 200)


# ---------------------------------------------------------------- Radiology
class RadiologyTests(Base):
    def procedure(self, price="2500.00"):
        price_item = PriceItem.objects.create(code="IMG_XR", name="Chest X-ray", amount=Decimal(price))
        return rd.save_procedure(self.radiologist, {"code": "XRCH", "name": "Chest X-ray", "modality": "XR",
                                                    "price_item": str(price_item.pk), "active": True})

    def order(self, proc):
        return rd.order_imaging(self.doctor, self.enc, proc, {"indication": "Cough and fever", "priority": "URGENT"})

    def through(self, order, critical=False):
        settle(self.billing_officer, self.enc)
        rd.arrive(self.radiologist, order)
        rd.perform(self.radiologist, order)
        rd.report(self.radiologist, order, {"findings": "Clear lungs", "impression": "Normal",
                                            "critical": critical})
        rd.verify(self.radiologist2, order)
        return rd.release(self.radiologist2, order)

    def test_full_flow_needs_a_different_verifier(self):
        order = self.order(self.procedure())
        self.assertEqual(order.charge.kind, "SERVICE")
        settle(self.billing_officer, self.enc)
        rd.arrive(self.radiologist, order)
        rd.perform(self.radiologist, order)
        rd.report(self.radiologist, order, {"findings": "F", "impression": "I"})
        with self.assertRaises(ValidationError):
            rd.verify(self.radiologist, order)
        rd.verify(self.radiologist2, order)
        rd.release(self.radiologist2, order)
        order.refresh_from_db()
        self.assertEqual(order.status, "RELEASED")

    def test_report_needs_a_performed_study_and_both_texts(self):
        order = self.order(self.procedure())
        with self.assertRaises(ValidationError):
            rd.report(self.radiologist, order, {"findings": "F", "impression": "I"})
        settle(self.billing_officer, self.enc)
        rd.arrive(self.radiologist, order)
        rd.perform(self.radiologist, order)
        with self.assertRaises(ValidationError) as ctx:
            rd.report(self.radiologist, order, {"findings": "", "impression": ""})
        self.assertIn("findings", ctx.exception.message_dict)

    def test_amendment_adds_a_version_and_needs_verifying_again(self):
        order = self.through(self.order(self.procedure()), critical=True)
        rd.amend(self.radiologist, order, {"findings": "F2", "impression": "I2", "reason": "Addendum"})
        order.refresh_from_db()
        self.assertEqual(order.status, "REPORTED")
        self.assertEqual(order.reports.count(), 2)
        self.assertEqual(order.reports.order_by("-version").first().findings, "F2")

    def test_consultation_cannot_complete_while_imaging_is_open(self):
        entry = self.consulting()
        d.add_note(self.doctor, entry, complaint="Cough", examination="", diagnosis="Pneumonia?", plan="")
        order = d.order_imaging(self.doctor, entry, self.procedure(),
                                {"indication": "Cough", "priority": "ROUTINE"})
        with self.assertRaises(ValidationError):
            d.complete(self.doctor, entry)
        self.through(order)
        d.complete(self.doctor, entry)
        entry.refresh_from_db()
        self.assertEqual(entry.status, "COMPLETED")

    def test_imaging_needs_a_price_and_an_indication(self):
        proc = rd.save_procedure(self.radiologist, {"code": "NP", "name": "No price", "modality": "US"})
        with self.assertRaises(ValidationError):
            rd.order_imaging(self.doctor, self.enc, proc, {"indication": "x", "priority": "ROUTINE"})
        priced = self.procedure()
        with self.assertRaises(ValidationError):
            rd.order_imaging(self.doctor, self.enc, priced, {"indication": "", "priority": "ROUTINE"})

    def test_only_radiology_catalogue_holders_edit_procedures(self):
        with self.assertRaises(PermissionDenied):
            rd.save_procedure(self.doctor, {"code": "Z", "name": "Z", "modality": "XR"})

    def test_radiology_worklist_page(self):
        self.client.force_login(self.radiologist)
        self.assertEqual(self.client.get(reverse("radiology:worklist")).status_code, 200)
        self.client.force_login(self.nurse)
        self.assertEqual(self.client.get(reverse("radiology:worklist")).status_code, 403)


# ---------------------------------------------------------------- Wards
class WardTests(Base):
    def setUp(self):
        super().setUp()
        self.ward = w.save_ward(self.admin, {"code": "MED", "name": "Medical ward"})
        self.bed1 = w.add_bed(self.admin, self.ward, {"label": "1"})
        self.bed2 = w.add_bed(self.admin, self.ward, {"label": "2"})
        bed_price = PriceItem.objects.create(code="BED_GEN", name="General bed day", amount=Decimal("1500.00"))
        self.bed_type = w.save_bed_type(self.admin, {"name": "General", "price_item": str(bed_price.pk)})
        w.set_bed_type(self.admin, self.bed1, self.bed_type)
        w.set_bed_type(self.admin, self.bed2, self.bed_type)

    def admit_data(self, **over):
        data = {"admission_type": "EMERGENCY", "reason": LONG_ADMISSION_REASON, "diagnosis": "Pneumonia",
                "expected_discharge": ""}
        data.update(over)
        return data

    def test_admission_takes_a_vacant_bed_and_marks_it_occupied(self):
        self.consulting()
        adm = w.admit(self.doctor, self.enc, self.bed1, self.admit_data())
        self.bed1.refresh_from_db()
        self.assertEqual(self.bed1.status, "OCCUPIED")
        self.assertEqual(adm.status, "ADMITTED")
        self.assertTrue(BedStatusLog.objects.filter(bed=self.bed1, to_status="OCCUPIED").exists())

    def test_occupied_bed_and_repeat_admission_are_refused(self):
        self.consulting()
        w.admit(self.doctor, self.enc, self.bed1, self.admit_data())
        with self.assertRaises(ValidationError):
            w.admit(self.doctor, self.enc, self.bed1, self.admit_data())
        with self.assertRaises(ValidationError):
            w.admit(self.doctor, self.enc, self.bed2, self.admit_data())

    def test_database_refuses_two_active_admissions_on_one_bed(self):
        self.consulting()
        adm = w.admit(self.doctor, self.enc, self.bed1, self.admit_data())
        second_patient = ps.create_patient(self.reception, first_name="Bo", last_name="Otieno", sex="M",
                                           date_of_birth=date(1980, 5, 5))
        enc2 = t.open_encounter(self.reception, second_patient, encounter_type="ROUTINE", chief_complaint="x")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Admission.objects.create(patient=second_patient, encounter=enc2, bed=adm.bed,
                                         admission_type="OTHER", reason="r", diagnosis="d",
                                         admitted_by=self.doctor)

    def test_admission_needs_reason_diagnosis_and_a_closed_visit_is_refused(self):
        self.consulting()
        with self.assertRaises(ValidationError):
            w.admit(self.doctor, self.enc, self.bed1, self.admit_data(reason="", diagnosis=""))
        self.enc.status = "CLOSED"
        self.enc.save(update_fields=["status"])
        with self.assertRaises(ValidationError):
            w.admit(self.doctor, self.enc, self.bed1, self.admit_data())

    def test_transfer_moves_the_patient_and_leaves_the_old_bed_cleaning(self):
        self.consulting()
        adm = w.admit(self.doctor, self.enc, self.bed1, self.admit_data())
        w.transfer(self.nurse, adm, self.bed2, "Needs isolation room")
        adm.refresh_from_db()
        self.bed1.refresh_from_db()
        self.bed2.refresh_from_db()
        self.assertEqual(adm.bed, self.bed2)
        self.assertEqual(self.bed1.status, "CLEANING")
        self.assertEqual(self.bed2.status, "OCCUPIED")
        self.assertEqual(adm.transfers.count(), 1)

    def test_transfer_to_an_occupied_bed_is_refused(self):
        self.consulting()
        adm = w.admit(self.doctor, self.enc, self.bed1, self.admit_data())
        other_patient = ps.create_patient(self.reception, first_name="Bo", last_name="Otieno", sex="M",
                                          date_of_birth=date(1980, 5, 5))
        enc2 = t.open_encounter(self.reception, other_patient, encounter_type="ROUTINE", chief_complaint="x")
        t.record_triage(self.triage_nurse, enc2, dict(VITALS, priority="2", doctor=str(self.other_doctor.pk)))
        settle(self.billing_officer, enc2)
        t.call_next(self.other_doctor, self.other_doctor)
        w.admit(self.other_doctor, enc2, self.bed2, self.admit_data())
        with self.assertRaises(ValidationError):
            w.transfer(self.nurse, adm, self.bed2, "Move")

    def test_discharge_needs_a_summary_then_the_bed_is_cleaned_and_made_ready(self):
        self.consulting()
        adm = w.admit(self.doctor, self.enc, self.bed1, self.admit_data())
        w.request_discharge(self.nurse, adm)
        other = staff_member("second.doctor@hospital.local", Role.DOCTOR).user
        ShiftSession.objects.create(staff=other.staff_profile, role=Role.DOCTOR, status="OPEN")
        with self.assertRaises(ValidationError):
            settle(self.billing_officer, self.enc)
            w.approve_discharge(other, adm, {"discharge_summary": "", "discharge_destination": "Home"})
        settle(self.billing_officer, self.enc)
        w.approve_discharge(other, adm, {"discharge_summary": "Improved on antibiotics",
                                         "discharge_destination": "Home", "follow_up": "Clinic in 1 week"})
        adm.refresh_from_db()
        self.bed1.refresh_from_db()
        self.assertEqual(adm.status, "DISCHARGED")
        self.assertEqual(self.bed1.status, "CLEANING")
        w.set_bed_status(self.nurse, self.bed1, "VACANT")
        self.bed1.refresh_from_db()
        self.assertEqual(self.bed1.status, "VACANT")

    def test_occupied_bed_cannot_be_taken_out_of_service_directly(self):
        self.consulting()
        w.admit(self.doctor, self.enc, self.bed1, self.admit_data())
        with self.assertRaises(ValidationError):
            w.set_bed_status(self.nurse, self.bed1, "OUT_OF_SERVICE", "Broken")

    def test_out_of_service_needs_a_reason(self):
        with self.assertRaises(ValidationError):
            w.set_bed_status(self.nurse, self.bed1, "OUT_OF_SERVICE", "")
        w.set_bed_status(self.nurse, self.bed1, "OUT_OF_SERVICE", "Drain repair")
        self.bed1.refresh_from_db()
        self.assertEqual(self.bed1.status, "OUT_OF_SERVICE")

    def test_only_configurers_set_up_wards(self):
        with self.assertRaises(PermissionDenied):
            w.save_ward(self.nurse, {"code": "X", "name": "X"})
        with self.assertRaises(PermissionDenied):
            w.add_bed(self.doctor, self.ward, {"label": "9"})

    def test_board_and_setup_pages(self):
        self.client.force_login(self.nurse)
        self.assertEqual(self.client.get(reverse("wards:board")).status_code, 200)
        self.assertEqual(self.client.get(reverse("wards:setup")).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("wards:setup")).status_code, 200)
        self.client.force_login(self.reception)
        self.assertEqual(self.client.get(reverse("wards:board")).status_code, 403)


# ---------------------------------------------------------------- Maternity
class MaternityTests(Base):
    def setUp(self):
        super().setUp()
        self.mother = ps.create_patient(self.reception, first_name="Grace", last_name="Akinyi", sex="F",
                                        date_of_birth=date(1995, 3, 3))
        self.form = {"gravida": "2", "parity": "1", "lmp": "2026-01-01", "edd": "2026-10-08", "risk_factors": ""}

    def test_pregnancy_opens_for_a_female_patient_only(self):
        with self.assertRaises(PermissionDenied):
            male = ps.create_patient(self.reception, first_name="Mo", last_name="Kip", sex="M",
                                     date_of_birth=date(1985, 1, 1))
            mat.open_pregnancy(self.nurse, male, self.form)

    def test_one_active_pregnancy_and_parity_not_above_gravida(self):
        mat.open_pregnancy(self.nurse, self.mother, self.form)
        with self.assertRaises(ValidationError):
            mat.open_pregnancy(self.nurse, self.mother, self.form)
        other = ps.create_patient(self.reception, first_name="Esi", last_name="Mwangi", sex="F",
                                  date_of_birth=date(1992, 2, 2))
        with self.assertRaises(ValidationError) as ctx:
            mat.open_pregnancy(self.nurse, other, dict(self.form, gravida="1", parity="3"))
        self.assertIn("parity", ctx.exception.message_dict)

    def test_visit_values_are_checked_for_plausibility(self):
        preg = mat.open_pregnancy(self.nurse, self.mother, self.form)
        with self.assertRaises(ValidationError) as ctx:
            mat.record_anc(self.nurse, preg, {"visit_date": "2026-03-01", "gestation_weeks": "60"})
        self.assertIn("gestation_weeks", ctx.exception.message_dict)
        with self.assertRaises(ValidationError):
            mat.record_anc(self.nurse, preg, {"visit_date": "2026-03-01", "systolic_mmhg": "120"})
        visit = mat.record_anc(self.nurse, preg, {"visit_date": "2026-03-01", "gestation_weeks": "12",
                                                  "weight_kg": "61.5", "systolic_mmhg": "118",
                                                  "diastolic_mmhg": "76"})
        self.assertEqual(visit.gestation_weeks, 12)

    def test_delivery_closes_the_pregnancy_and_newborns_are_numbered(self):
        preg = mat.open_pregnancy(self.nurse, self.mother, self.form)
        visit = priced_delivery(self.admin, self.reception, self.mother)
        when = (timezone.now() - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")
        delivery = mat.record_delivery(self.nurse, preg, {"delivered_at": when, "delivery_type": "VAGINAL",
                                                          "outcome": "LIVE_BIRTH", "attendant": "Midwife A",
                                                          "encounter": str(visit.pk)})
        preg.refresh_from_db()
        self.assertEqual(preg.status, "DELIVERED")
        twin = {"temporary_name": "Baby A", "sex": "F", "birth_order": "1", "apgar_1": "8", "apgar_5": "9"}
        mat.add_newborn(self.nurse, delivery, twin)
        mat.add_newborn(self.nurse, delivery, dict(twin, temporary_name="Baby B", sex="M", birth_order="2"))
        self.assertEqual(Newborn.objects.filter(delivery=delivery).count(), 2)
        with self.assertRaises(ValidationError):
            mat.add_newborn(self.nurse, delivery, dict(twin, birth_order="2"))
        with self.assertRaises(ValidationError):
            mat.record_anc(self.nurse, preg, {"visit_date": "2026-03-01"})

    def test_apgar_out_of_range_and_future_delivery_are_refused(self):
        preg = mat.open_pregnancy(self.nurse, self.mother, self.form)
        visit = priced_delivery(self.admin, self.reception, self.mother)
        future = (timezone.now() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
        with self.assertRaises(ValidationError):
            mat.record_delivery(self.nurse, preg, {"delivered_at": future, "delivery_type": "VAGINAL",
                                                   "outcome": "LIVE_BIRTH", "attendant": "A",
                                                   "encounter": str(visit.pk)})
        delivery = mat.record_delivery(self.nurse, preg, {
            "delivered_at": (timezone.now() - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"),
            "delivery_type": "CAESAREAN", "outcome": "LIVE_BIRTH", "attendant": "Dr X",
            "encounter": str(visit.pk)})
        with self.assertRaises(ValidationError):
            mat.add_newborn(self.nurse, delivery, {"temporary_name": "B", "sex": "F", "birth_order": "1",
                                                   "apgar_1": "11"})

    def test_maternity_roles_and_pages(self):
        self.client.force_login(self.nurse)
        self.assertEqual(self.client.get(reverse("maternity:list")).status_code, 200)
        self.client.force_login(self.reception)
        self.assertEqual(self.client.get(reverse("maternity:list")).status_code, 403)

    def test_maternity_detail_page_renders_for_a_pregnancy(self):
        preg = mat.open_pregnancy(self.nurse, self.mother, self.form)
        self.client.force_login(self.nurse)
        response = self.client.get(reverse("maternity:detail", args=[preg.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Antenatal visits")


class ConsultationIntegrationTests(Base):
    def test_doctor_prescribes_and_orders_from_the_consultation(self):
        entry = self.consulting()
        med = self.medicine()
        rx = d.prescribe(self.doctor, entry, med, {"dose": "1", "frequency": "BD", "duration_days": "2",
                                                   "quantity": "4"})
        self.assertIsInstance(rx, Prescription)
        self.client.force_login(self.doctor)
        page = self.client.get(reverse("doctors_portal:consultation", args=[self.enc.pk]))
        self.assertContains(page, "Prescriptions")
        self.assertContains(page, "Scans")
        self.assertContains(page, "Admission")

    def test_other_doctor_cannot_prescribe_into_someone_elses_consultation(self):
        self.consulting()
        with self.assertRaises(PermissionDenied):
            d.assigned_entry(self.other_doctor, self.enc)
