"""Step 4 surgery: consent gate, reason codes, team, anaesthetic and recovery records, two-person sign-off."""
from datetime import timedelta
from decimal import Decimal
from tempfile import mkdtemp

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone

from surgery import services as s
from surgery.models import SurgicalCase, SurgicalSignOff

from .test_clinical_modules import Base

MEDIA = mkdtemp()


def pdf(name="consent.pdf"):
    return SimpleUploadedFile(name, b"%PDF-1.4 test", content_type="application/pdf")


@override_settings(MEDIA_ROOT=MEDIA)
class SurgeryStep4Tests(Base):
    def setUp(self):
        super().setUp()
        self.theatre = s.save_theatre(self.admin, {"name": "Theatre 9", "active": True})
        price = Decimal("30000.00")
        self.procedure = s.save_procedure(self.admin, {"code": "HERN", "name": "Hernia repair",
                                                       "price": str(price), "active": True})
        start = timezone.localtime(timezone.now() + timedelta(days=2)).replace(tzinfo=None, second=0, microsecond=0)
        self.case = s.book(self.doctor, self.enc, {
            "procedure": str(self.procedure.pk), "theatre": str(self.theatre.pk),
            "scheduled_start": start.isoformat(timespec="minutes"), "expected_minutes": "60",
            "priority": "ROUTINE", "indication": "Inguinal hernia"})
        self.all_on = {f: "on" for f, _ in SurgicalCase.CHECKLIST}

    def consent(self, case=None):
        return s.record_consent(self.doctor, case or self.case, {
            "signed_by_name": "Ann Wanjiru", "witnessed_by": "Nurse Joy", "relationship": "SELF",
            "typed_signature": "Ann Wanjiru",
            "signed_at": timezone.now().isoformat(timespec="minutes")}, pdf())

    def ready(self):
        self.consent()
        s.update_checklist(self.doctor, self.case, self.all_on)
        self.case.refresh_from_db()
        s.record_pre_op_vitals(self.doctor, self.case, {"temperature_c": "36.8", "pulse_bpm": "80", "systolic_mmhg": "120",
        "diastolic_mmhg": "80", "respiratory_rate": "16", "spo2_percent": "98",
        "weight_kg": "70"})
        s.add_team_member(self.doctor, self.case, {"role": "ANAESTHETIST", "name": "Dr Anaes"})
        s.start(self.doctor, self.case)
        self.case.refresh_from_db()
        record = self.case.record
        record.started_at = timezone.now() - timedelta(hours=2)
        record.save(update_fields=["started_at"])
        return self.case

    def test_checklist_refuses_consent_without_a_signed_form(self):
        with self.assertRaises(ValidationError) as ctx:
            s.update_checklist(self.doctor, self.case, self.all_on)
        self.assertIn("consent_signed", ctx.exception.message_dict)
        self.case.refresh_from_db()
        self.assertEqual(self.case.status, "BOOKED")

    def test_consent_form_must_be_a_pdf_or_image(self):
        with self.assertRaises(ValidationError) as ctx:
            s.record_consent(self.doctor, self.case, {"signed_by_name": "A", "witnessed_by": "B",
                                                      "signed_at": timezone.now().isoformat(timespec="minutes")},
                             SimpleUploadedFile("form.exe", b"x"))
        self.assertIn("form", ctx.exception.message_dict)

    def test_one_consent_form_per_case(self):
        self.consent()
        with self.assertRaises(ValidationError):
            self.consent()

    def test_cancel_needs_a_reason_code_and_detail_for_other(self):
        with self.assertRaises(ValidationError):
            s.stop(self.doctor, self.case, "CANCELLED", "gone home", "")
        with self.assertRaises(ValidationError):
            s.stop(self.doctor, self.case, "CANCELLED", "", "OTHER")
        s.stop(self.doctor, self.case, "CANCELLED", "", "NO_BED")
        self.case.refresh_from_db()
        self.assertEqual((self.case.status, self.case.reason_code), ("CANCELLED", "NO_BED"))

    def test_team_needs_a_role_and_name(self):
        with self.assertRaises(ValidationError):
            s.add_team_member(self.doctor, self.case, {"role": "", "name": "X"})
        member = s.add_team_member(self.doctor, self.case, {"role": "SURGEON", "name": "Dr Okoth"})
        self.assertEqual(member.role, "SURGEON")

    def test_anaesthetic_events_only_while_in_theatre(self):
        with self.assertRaises(ValidationError):
            s.add_anaesthetic_event(self.doctor, self.case, {"at": timezone.now().isoformat(timespec="minutes"),
                                                             "event": "Airway secured"})
        self.ready()
        s.add_anaesthetic_event(self.doctor, self.case, {"at": timezone.now().isoformat(timespec="minutes"),
                                                         "event": "Airway secured"})
        self.assertEqual(self.case.anaesthetic_events.count(), 1)

    def test_complication_is_chosen_from_the_list(self):
        self.ready()
        with self.assertRaises(ValidationError):
            s.add_complication(self.doctor, self.case, {"kind": "MADE_UP"})
        s.add_complication(self.doctor, self.case, {"kind": "BLEEDING", "description": "Controlled"})
        self.assertEqual(self.case.complication_entries.count(), 1)

    def complete(self):
        self.ready()
        s.complete(self.doctor, self.case, {
            "procedure_performed": "Mesh repair", "anaesthesia_type": "General",
            "recovery_disposition": "WARD",
            "ended_at": (timezone.now() - timedelta(minutes=1)).isoformat(timespec="minutes")})
        self.case.refresh_from_db()

    def test_recovery_observations_after_completion_with_range_checks(self):
        self.complete()
        with self.assertRaises(ValidationError):
            s.add_recovery_observation(self.doctor, self.case, {"at": timezone.now().isoformat(timespec="minutes"),
                                                                "spo2": "140"})
        obs = s.add_recovery_observation(self.doctor, self.case, {
            "at": timezone.now().isoformat(timespec="minutes"), "pulse": "82", "spo2": "98", "pain_score": "3"})
        self.assertEqual(obs.spo2, 98)

    def test_sign_off_needs_two_different_people(self):
        self.ready()
        s.add_team_member(self.doctor, self.case, {"role": "ANAESTHETIST", "name": "Dr Anaes"})
        s.add_team_member(self.doctor, self.case, {"role": "SURGEON", "name": "Dr Surgeon", "user": self.doctor.pk})
        s.time_out(self.doctor, self.case, {"time_out_note": "Identity, site and consent confirmed."})
        s.incision(self.doctor, self.case)
        s.closure(self.doctor, self.case)
        s.sign_out(self.doctor, self.case, {"sign_out_note": "Swabs and instruments counted correct."})
        s.complete(self.doctor, self.case, {
            "procedure_performed": "Mesh repair", "anaesthesia_type": "General",
            "recovery_disposition": "WARD",
            "ended_at": (timezone.now() - timedelta(minutes=1)).isoformat(timespec="minutes")})
        self.case.refresh_from_db()
        with self.assertRaises(ValidationError):
            s.sign_off(self.other_doctor, self.case, "SURGEON")  # not the operating surgeon
        s.sign_off(self.doctor, self.case, "SURGEON")
        with self.assertRaises(ValidationError):
            s.sign_off(self.doctor, self.case, "ANAESTHETIST")  # same person as surgeon
        s.sign_off(self.other_doctor, self.case, "ANAESTHETIST")
        self.assertEqual(SurgicalSignOff.objects.filter(case=self.case).count(), 2)
        with self.assertRaises(ValidationError):
            s.sign_off(self.doctor, self.case, "SURGEON")  # already signed
