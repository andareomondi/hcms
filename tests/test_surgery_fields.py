"""v1 surgery case fields: pre-op vitals, consent relationship and typed signature, theatre checkpoints,
owed balance and age on the case, and the two-person sign-off. Service rules are exercised directly; the
screen and the 403 checks go through the views."""
from datetime import timedelta
from decimal import Decimal
from tempfile import mkdtemp

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from patients.services import age_on, current_profile
from surgery import services as s
from surgery.models import SurgicalCase, TheatreRecord

from .test_clinical_modules import Base

MEDIA = mkdtemp()

VITALS = {"temperature_c": "36.8", "pulse_bpm": "80", "systolic_mmhg": "120", "diastolic_mmhg": "80",
          "respiratory_rate": "16", "spo2_percent": "98", "weight_kg": "70"}
NOTE = "Identity, site and procedure confirmed."


def pdf():
    return SimpleUploadedFile("consent.pdf", b"%PDF-1.4 test", content_type="application/pdf")


@override_settings(MEDIA_ROOT=MEDIA)
class SurgeryFieldTests(Base):
    def setUp(self):
        super().setUp()
        self.theatre = s.save_theatre(self.admin, {"name": "Theatre 9", "active": True})
        self.procedure = s.save_procedure(self.admin, {"code": "HERN", "name": "Hernia repair",
                                                       "price": "30000.00", "active": True})
        start = timezone.localtime(timezone.now() + timedelta(days=2)).replace(tzinfo=None, second=0, microsecond=0)
        self.case = s.book(self.doctor, self.enc, {
            "procedure": str(self.procedure.pk), "theatre": str(self.theatre.pk),
            "scheduled_start": start.isoformat(timespec="minutes"), "expected_minutes": "60",
            "priority": "ROUTINE", "indication": "Inguinal hernia"})

    def consent(self, **over):
        data = {"signed_by_name": "Ann Wanjiru", "witnessed_by": "Nurse Joy", "relationship": "SELF",
                "typed_signature": "Ann Wanjiru", "signed_at": timezone.now().isoformat(timespec="minutes")}
        data.update(over)
        return s.record_consent(self.doctor, self.case, data, pdf())

    def pre_op(self):
        result = s.record_pre_op_vitals(self.doctor, self.case, VITALS)
        self.case.refresh_from_db()
        return result

    def in_theatre(self):
        self.consent()
        self.pre_op()
        s.add_team_member(self.doctor, self.case, {"role": "SURGEON", "name": "Dr Surgeon", "user": self.doctor.pk})
        s.add_team_member(self.doctor, self.case, {"role": "ANAESTHETIST", "name": "Dr Anaes"})
        self.case.refresh_from_db()
        s.update_checklist(self.doctor, self.case, {f: "on" for f, _ in SurgicalCase.CHECKLIST})
        self.case.refresh_from_db()
        s.start(self.doctor, self.case)
        self.case.refresh_from_db()
        record = self.case.record
        record.started_at = timezone.now() - timedelta(hours=2)
        record.save(update_fields=["started_at"])
        self.case.refresh_from_db()

    # Pre-op vitals

    def test_vital_outside_range_is_rejected(self):
        with self.assertRaises(ValidationError) as ctx:
            s.record_pre_op_vitals(self.doctor, self.case, dict(VITALS, pulse_bpm="999"))
        self.assertIn("pulse_bpm", ctx.exception.message_dict)
        self.case.refresh_from_db()
        self.assertIsNone(self.case.pre_op_recorded_at)

    def test_pulse_and_systolic_are_required(self):
        with self.assertRaises(ValidationError) as ctx:
            s.record_pre_op_vitals(self.doctor, self.case, dict(VITALS, systolic_mmhg=""))
        self.assertIn("systolic_mmhg", ctx.exception.message_dict)

    def test_pre_op_vitals_are_recorded_once(self):
        self.pre_op()
        with self.assertRaises(ValidationError):
            s.record_pre_op_vitals(self.doctor, self.case, VITALS)

    # Consent

    def test_consent_stores_relationship_and_typed_signature(self):
        consent = self.consent()
        consent.refresh_from_db()
        self.assertEqual(consent.relationship, "SELF")
        self.assertEqual(consent.typed_signature, "Ann Wanjiru")

    def test_typed_signature_must_match_signer(self):
        with self.assertRaises(ValidationError) as ctx:
            self.consent(typed_signature="Someone Else")
        self.assertIn("typed_signature", ctx.exception.message_dict)

    def test_minor_needs_a_parent_or_guardian_to_sign(self):
        from datetime import date
        profile = current_profile(self.patient)
        profile.date_of_birth = date(2020, 1, 1)
        profile.save(update_fields=["date_of_birth"])
        with self.assertRaises(ValidationError) as ctx:
            self.consent(relationship="SELF", signed_by_name="Kim Wanjiru", typed_signature="Kim Wanjiru")
        self.assertIn("relationship", ctx.exception.message_dict)
        consent = self.consent(relationship="PARENT", signed_by_name="Ann Wanjiru", typed_signature="Ann Wanjiru")
        self.assertEqual(consent.relationship, "PARENT")

    # Checkpoints

    def test_checkpoints_are_recorded_in_order(self):
        self.in_theatre()
        with self.assertRaises(ValidationError):
            s.incision(self.doctor, self.case)
        s.time_out(self.doctor, self.case, {"time_out_note": NOTE})
        s.incision(self.doctor, self.case)
        s.closure(self.doctor, self.case)
        s.sign_out(self.doctor, self.case, {"sign_out_note": "Swabs and instruments counted correct."})
        record = TheatreRecord.objects.get(case=self.case)
        self.assertLessEqual(record.time_out_at, record.incision_at)
        self.assertLessEqual(record.incision_at, record.closure_at)
        self.assertLessEqual(record.closure_at, record.sign_out_at)

    def test_closure_cannot_precede_incision(self):
        self.in_theatre()
        s.time_out(self.doctor, self.case, {"time_out_note": NOTE})
        with self.assertRaises(ValidationError) as ctx:
            s.closure(self.doctor, self.case)
        self.assertIn("incision", " ".join(ctx.exception.messages).lower())
        self.assertIsNone(TheatreRecord.objects.get(case=self.case).closure_at)

    def test_checkpoint_note_must_be_long_enough(self):
        self.in_theatre()
        with self.assertRaises(ValidationError) as ctx:
            s.time_out(self.doctor, self.case, {"time_out_note": "ok"})
        self.assertIn("time_out_note", ctx.exception.message_dict)

    # Gates and sign-off

    def test_case_cannot_start_without_pre_op_vitals(self):
        self.consent()
        s.add_team_member(self.doctor, self.case, {"role": "ANAESTHETIST", "name": "Dr Anaes"})
        s.update_checklist(self.doctor, self.case, {f: "on" for f, _ in SurgicalCase.CHECKLIST})
        self.case.refresh_from_db()
        with self.assertRaises(ValidationError):
            s.start(self.doctor, self.case)
        self.case.refresh_from_db()
        self.assertEqual(self.case.status, "READY")

    def test_sign_off_needs_two_different_people(self):
        self.in_theatre()
        s.time_out(self.doctor, self.case, {"time_out_note": NOTE})
        s.incision(self.doctor, self.case)
        s.closure(self.doctor, self.case)
        s.sign_out(self.doctor, self.case, {"sign_out_note": "Swabs and instruments counted correct."})
        s.complete(self.doctor, self.case, {
            "procedure_performed": "Mesh repair", "anaesthesia_type": "General",
            "recovery_disposition": "WARD",
            "ended_at": (timezone.now() - timedelta(minutes=1)).isoformat(timespec="minutes")})
        self.case.refresh_from_db()
        with self.assertRaises(ValidationError):
            s.sign_off(self.doctor, self.case, "ANAESTHETIST")
        s.sign_off(self.doctor, self.case, "SURGEON")
        with self.assertRaises(ValidationError):
            s.sign_off(self.doctor, self.case, "SURGEON")

    # Screen: owed balance and age for an authorised user, 403 otherwise

    def test_owed_balance_and_age_show_for_authorised_user(self):
        self.client.force_login(self.doctor)
        response = self.client.get(reverse("surgery:case", args=[self.case.pk]))
        self.assertEqual(response.status_code, 200)
        dob = current_profile(self.patient).date_of_birth
        self.assertContains(response, f"Age {age_on(dob)}")
        self.assertContains(response, "Owed")
        self.assertContains(response, "Elective")

    def test_role_without_capability_gets_403(self):
        self.client.force_login(self.reception)
        self.assertEqual(self.client.get(reverse("surgery:case", args=[self.case.pk])).status_code, 403)
        response = self.client.post(reverse("surgery:record", args=[self.case.pk, "pre_op"]), VITALS)
        self.assertEqual(response.status_code, 403)
        self.case.refresh_from_db()
        self.assertIsNone(self.case.pre_op_recorded_at)


class SurgeryTeamRuleTests(SurgeryFieldTests):
    """v1 limits time-out and sign-out to the team: a linked account on this case, with the right role."""

    def test_clinician_not_on_the_team_cannot_record_time_out(self):
        self.in_theatre()
        with self.assertRaises(ValidationError):
            s.time_out(self.other_doctor, self.case, {"time_out_note": NOTE})
        self.assertIsNone(TheatreRecord.objects.get(case=self.case).time_out_at)

    def test_linked_surgeon_can_record_time_out_and_sign_out(self):
        self.in_theatre()
        s.time_out(self.doctor, self.case, {"time_out_note": NOTE})
        s.incision(self.doctor, self.case)
        s.closure(self.doctor, self.case)
        s.sign_out(self.doctor, self.case, {"sign_out_note": "Swabs and instruments counted correct."})
        self.assertIsNotNone(TheatreRecord.objects.get(case=self.case).sign_out_at)

    def test_team_member_account_must_be_allowed_to_record_surgery(self):
        self.consent()
        with self.assertRaises(ValidationError):
            s.add_team_member(self.doctor, self.case, {"role": "SCRUB", "name": "x",
                                                       "user": self.reception.pk})

    def test_team_member_takes_name_from_linked_account(self):
        member = s.add_team_member(self.doctor, self.case, {"role": "CIRCULATOR", "name": "",
                                                            "user": self.nurse.pk})
        self.assertEqual(member.user, self.nurse)
        self.assertEqual(member.name, self.nurse.get_full_name() or self.nurse.email)


class SurgeryPaymentGateTests(SurgeryFieldTests):
    """Elective cases need a deposit or payment before they start. Emergencies may start unpaid with a reason."""

    def ready_for_start(self):
        self.consent()
        self.pre_op()
        s.add_team_member(self.doctor, self.case, {"role": "SURGEON", "name": "Dr Surgeon", "user": self.doctor.pk})
        s.add_team_member(self.doctor, self.case, {"role": "ANAESTHETIST", "name": "Dr Anaes"})
        s.update_checklist(self.doctor, self.case, {f: "on" for f, _ in SurgicalCase.CHECKLIST})
        self.case.refresh_from_db()

    def owe_surgery_fee(self):
        from billing import services as billing
        charge = billing.create_service_charge(self.admin, self.enc, price=Decimal("30000.00"),
                                               description="Hernia repair")
        billing.approve_charge(self.billing_officer, charge)

    def test_elective_case_refused_while_unpaid(self):
        self.ready_for_start()
        self.owe_surgery_fee()
        with self.assertRaises(ValidationError):
            s.start(self.doctor, self.case)
        self.case.refresh_from_db()
        self.assertEqual(self.case.status, "READY")

    def test_elective_case_starts_after_a_deposit(self):
        from billing import services as billing
        self.ready_for_start()
        self.owe_surgery_fee()
        billing.record_payment(self.billing_officer, self.enc, amount=Decimal("5000.00"), method="CASH")
        s.start(self.doctor, self.case)
        self.case.refresh_from_db()
        self.assertEqual(self.case.status, "IN_THEATRE")

    def test_emergency_starts_unpaid_only_with_a_reason_that_is_stored(self):
        self.ready_for_start()
        SurgicalCase.objects.filter(pk=self.case.pk).update(priority="EMERGENCY")
        self.case.refresh_from_db()
        self.owe_surgery_fee()
        with self.assertRaises(ValidationError):
            s.start(self.doctor, self.case, reason="too short")
        s.start(self.doctor, self.case, reason="Bleeding; could not wait for payment to be settled.")
        self.assertIn("could not wait", TheatreRecord.objects.get(case=self.case).emergency_start_reason)
