"""Step 4 finish: theatre stock, post-op bed, labour ward, delivery billing, vaccines, name correction, EDD."""
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone

from maternity import services as m
from maternity.models import LabourBed, LabourStay, NameCorrection, Newborn, Vaccination
from patients import services as ps
from surgery import services as s
from surgery.models import SurgicalCase, TheatreStockMovement
from wards import services as w

from .helpers import LONG_ADMISSION_REASON
from .test_clinical_modules import Base
from tempfile import mkdtemp

MEDIA = mkdtemp()


def future(days=2):
    return timezone.localtime(timezone.now() + timedelta(days=days)).replace(tzinfo=None, second=0, microsecond=0)


@override_settings(MEDIA_ROOT=MEDIA)
class TheatreStockTests(Base):
    def setUp(self):
        super().setUp()
        self.theatre = s.save_theatre(self.admin, {"name": "Theatre T", "active": True})
        price = Decimal("20000.00")
        self.procedure = s.save_procedure(self.admin, {"code": "LAPC", "name": "Lap chole",
                                                       "price": str(price), "active": True})
        self.case = s.book(self.doctor, self.enc, {
            "procedure": str(self.procedure.pk), "theatre": str(self.theatre.pk),
            "scheduled_start": future().isoformat(timespec="minutes"), "expected_minutes": "60",
            "priority": "ROUTINE", "indication": "Gallstones"})
        s.record_consent(self.doctor, self.case, {"signed_by_name": "Ann Wanjiru", "witnessed_by": "B",
                                                  "relationship": "SELF", "typed_signature": "Ann Wanjiru",
                                                  "signed_at": timezone.now().isoformat(timespec="minutes")},
                         SimpleUploadedFile("c.pdf", b"%PDF", content_type="application/pdf"))
        s.update_checklist(self.doctor, self.case, {f: "on" for f, _ in SurgicalCase.CHECKLIST})
        self.case.refresh_from_db()
        s.record_pre_op_vitals(self.doctor, self.case, {"temperature_c": "36.8", "pulse_bpm": "80", "systolic_mmhg": "120",
        "diastolic_mmhg": "80", "respiratory_rate": "16", "spo2_percent": "98",
        "weight_kg": "70"})
        s.add_team_member(self.doctor, self.case, {"role": "ANAESTHETIST", "name": "Dr Anaes"})
        s.start(self.doctor, self.case)
        self.case.refresh_from_db()
        self.case.record.started_at = timezone.now() - timedelta(hours=2)
        self.case.record.save(update_fields=["started_at"])
        self.item = s.save_stock_item(self.admin, {"code": "SUT", "name": "Suture 2-0", "unit": "pack",
                                                   "reorder_level": "3"})
        self.expiry = (timezone.localdate() + timedelta(days=200)).isoformat()

    def receive(self, number="B1", qty="10", expiry=None):
        return s.receive_stock(self.doctor, self.item, {"batch_number": number, "quantity": qty,
                                                        "expiry_date": expiry or self.expiry})

    def test_receive_then_use_on_the_case_reduces_stock(self):
        batch = self.receive()
        s.use_stock(self.doctor, self.case, batch, 3)
        self.assertEqual(s.on_hand(batch), 7)
        self.assertTrue(TheatreStockMovement.objects.filter(batch=batch, kind="USE", case=self.case).exists())

    def test_cannot_use_more_than_on_hand_or_expired_stock(self):
        batch = self.receive(qty="2")
        with self.assertRaises(ValidationError):
            s.use_stock(self.doctor, self.case, batch, 5)
        from surgery.models import TheatreStockBatch
        old = TheatreStockBatch.objects.create(item=self.item, batch_number="OLD",
                                               expiry_date=timezone.localdate() - timedelta(days=1),
                                               received_by=self.doctor)
        TheatreStockMovement.objects.create(batch=old, kind="RECEIPT", quantity=5, actor=self.doctor)
        with self.assertRaises(ValidationError):
            s.use_stock(self.doctor, self.case, old, 1)

    def test_stock_is_only_used_while_in_theatre(self):
        batch = self.receive()
        s.complete(self.doctor, self.case, {
            "procedure_performed": "Lap chole", "anaesthesia_type": "General", "recovery_disposition": "WARD",
            "ended_at": (timezone.now() - timedelta(minutes=1)).isoformat(timespec="minutes")})
        self.case.refresh_from_db()
        with self.assertRaises(ValidationError):
            s.use_stock(self.doctor, self.case, batch, 1)

    def test_adjustment_needs_a_reason_and_cannot_go_below_zero(self):
        batch = self.receive(qty="4")
        with self.assertRaises(ValidationError):
            s.adjust_stock(self.admin, batch, -1, "")
        with self.assertRaises(ValidationError):
            s.adjust_stock(self.admin, batch, -9, "Miscount")
        s.adjust_stock(self.admin, batch, -1, "Miscount on count")
        self.assertEqual(s.on_hand(batch), 3)

    def test_nurse_cannot_change_the_catalogue(self):
        from django.core.exceptions import PermissionDenied
        with self.assertRaises(PermissionDenied):
            s.save_stock_item(self.nurse, {"code": "X", "name": "X"})


@override_settings(MEDIA_ROOT=MEDIA)
class PostOpBedTests(Base):
    def setUp(self):
        super().setUp()
        self.theatre = s.save_theatre(self.admin, {"name": "Theatre P", "active": True})
        price = Decimal("9000.00")
        self.procedure = s.save_procedure(self.admin, {"code": "APPO", "name": "Appendicectomy",
                                                       "price": str(price), "active": True})
        self.ward = w.save_ward(self.admin, {"code": "SUR", "name": "Surgical ward"})
        self.bed = w.add_bed(self.admin, self.ward, {"label": "S1"})
        bed_price = Decimal("1500.00")
        bed_type = w.save_bed_type(self.admin, {"name": "Surgical", "price": str(bed_price)})
        w.set_bed_type(self.admin, self.bed, bed_type)
        self.case = s.book(self.doctor, self.enc, {
            "procedure": str(self.procedure.pk), "theatre": str(self.theatre.pk),
            "scheduled_start": future().isoformat(timespec="minutes"), "expected_minutes": "60",
            "priority": "ROUTINE", "indication": "Appendicitis"})
        s.record_consent(self.doctor, self.case, {"signed_by_name": "Ann Wanjiru", "witnessed_by": "B",
                                                  "relationship": "SELF", "typed_signature": "Ann Wanjiru",
                                                  "signed_at": timezone.now().isoformat(timespec="minutes")},
                         SimpleUploadedFile("c.pdf", b"%PDF", content_type="application/pdf"))
        s.update_checklist(self.doctor, self.case, {f: "on" for f, _ in SurgicalCase.CHECKLIST})
        self.case.refresh_from_db()
        s.record_pre_op_vitals(self.doctor, self.case, {"temperature_c": "36.8", "pulse_bpm": "80", "systolic_mmhg": "120",
        "diastolic_mmhg": "80", "respiratory_rate": "16", "spo2_percent": "98",
        "weight_kg": "70"})
        s.add_team_member(self.doctor, self.case, {"role": "ANAESTHETIST", "name": "Dr Anaes"})
        s.start(self.doctor, self.case)
        self.case.refresh_from_db()
        self.case.record.started_at = timezone.now() - timedelta(hours=2)
        self.case.record.save(update_fields=["started_at"])

    def test_post_op_bed_admits_the_patient_on_completion(self):
        # A surgical case blocks visit completion, so the visit is still in consultation when the case ends.
        self.consulting()
        s.complete(self.doctor, self.case, {
            "procedure_performed": "Appendicectomy", "anaesthesia_type": "General",
            "recovery_disposition": "WARD", "post_op_bed": str(self.bed.pk), "post_op_reason": LONG_ADMISSION_REASON,
            "ended_at": (timezone.now() - timedelta(minutes=1)).isoformat(timespec="minutes")})
        self.bed.refresh_from_db()
        self.assertEqual(self.bed.status, "OCCUPIED")
        self.case.refresh_from_db()
        self.assertEqual(self.case.record.post_op_bed_id, self.bed.pk)

    def test_nurse_cannot_admit_to_the_post_op_bed(self):
        with self.assertRaises(ValidationError):
            s.complete(self.nurse, self.case, {
                "procedure_performed": "Appendicectomy", "anaesthesia_type": "General",
                "recovery_disposition": "WARD", "post_op_bed": str(self.bed.pk), "post_op_reason": LONG_ADMISSION_REASON,
                "ended_at": (timezone.now() - timedelta(minutes=1)).isoformat(timespec="minutes")})


@override_settings(MEDIA_ROOT=MEDIA)
class MaternityFinishTests(Base):
    def setUp(self):
        super().setUp()
        self.pregnancy = m.open_pregnancy(self.doctor, self.patient, {
            "gravida": "1", "parity": "0", "lmp": (timezone.localdate() - timedelta(days=100)).isoformat()})
        self.price = Decimal("15000.00")
        m.save_delivery_price(self.admin, {"delivery_type": "VAGINAL", "price": str(self.price)})
        self.bed = LabourBed.objects.create(name="Labour 1")
        self.bed2 = LabourBed.objects.create(name="Labour 2")
        self.dates = {"delivered_at": (timezone.now() - timedelta(hours=1)).isoformat(timespec="minutes"),
                      "delivery_type": "VAGINAL", "outcome": "LIVE_BIRTH", "attendant": "Midwife Esther",
                      "encounter": str(self.enc.pk)}

    def test_edd_is_derived_from_lmp_when_blank(self):
        self.assertEqual(self.pregnancy.edd, self.pregnancy.lmp + timedelta(days=280))

    def test_delivery_is_refused_without_a_price_and_billed_with_one(self):
        from maternity.models import DeliveryPrice
        DeliveryPrice.objects.all().delete()
        with self.assertRaises(ValidationError) as ctx:
            m.record_delivery(self.doctor, self.pregnancy, dict(self.dates))
        self.assertIn("delivery_type", ctx.exception.message_dict)
        m.save_delivery_price(self.admin, {"delivery_type": "VAGINAL", "price": str(self.price)})
        delivery = m.record_delivery(self.doctor, self.pregnancy, dict(self.dates))
        self.assertIsNotNone(delivery.charge)
        self.assertEqual(delivery.charge.amount, Decimal("15000.00"))

    def test_labour_stay_closes_on_delivery(self):
        stay = m.admit_labour(self.doctor, self.pregnancy, self.bed, self.enc)
        m.record_delivery(self.doctor, self.pregnancy, dict(self.dates))
        stay.refresh_from_db()
        self.assertEqual(stay.status, "DELIVERED")

    def test_labour_bed_cannot_hold_two_patients(self):
        m.admit_labour(self.doctor, self.pregnancy, self.bed, self.enc)
        other = ps.create_patient(self.reception, first_name="Bea", last_name="Otieno", sex="F",
                                  date_of_birth=date(1992, 3, 3))
        other_pregnancy = m.open_pregnancy(self.doctor, other, {"gravida": "1", "parity": "0"})
        other_enc = self.enc.__class__.objects.create(patient=other, encounter_type="EMERGENCY",
                                                      chief_complaint="Labour", opened_by=self.reception)
        with self.assertRaises(ValidationError):
            m.admit_labour(self.doctor, other_pregnancy, self.bed, other_enc)

    def test_newborn_gets_the_schedule_and_vaccines_draw_pharmacy_stock(self):
        delivery = m.record_delivery(self.doctor, self.pregnancy, dict(self.dates))
        m.add_newborn(self.doctor, delivery, {"temporary_name": "Baby Ann", "sex": "F", "birth_order": "1"})
        newborn = Newborn.objects.get(delivery=delivery)
        self.assertEqual(newborn.vaccinations.count(), 16)
        bcg = newborn.vaccinations.get(code="BCG")
        self.assertEqual(bcg.due_date, newborn.delivery.delivered_at.date())
        medicine = self.medicine(code="BCG", price="50.00")
        batch = self.stock(medicine, "BCG-1", (timezone.localdate() + timedelta(days=300)).isoformat(), 5)
        with self.assertRaises(ValidationError):
            m.give_vaccine(self.doctor, newborn.vaccinations.get(code="OPV0"), batch, timezone.now())
        m.give_vaccine(self.doctor, bcg, batch, timezone.now())
        bcg.refresh_from_db()
        self.assertIsNotNone(bcg.given_at)
        from pharmacy.services import on_hand
        self.assertEqual(on_hand(batch), 4)

    def test_name_correction_needs_a_second_person_with_patient_correct(self):
        delivery = m.record_delivery(self.doctor, self.pregnancy, dict(self.dates))
        m.add_newborn(self.doctor, delivery, {"temporary_name": "Baby Ann", "sex": "F", "birth_order": "1"})
        newborn = Newborn.objects.get(delivery=delivery)
        correction = m.request_name_correction(self.doctor, newborn, {
            "first_name": "Amina", "last_name": "Wanjiru", "reason": "Name written wrongly on the card"})
        with self.assertRaises(ValidationError):
            m.decide_name_correction(self.doctor, correction, True)
        m.decide_name_correction(self.admin, correction, True, "Checked against the card")
        correction.refresh_from_db()
        self.assertEqual(correction.status, "APPLIED")
        from patients.services import current_profile
        self.assertEqual(current_profile(newborn.patient).first_name, "Amina")
