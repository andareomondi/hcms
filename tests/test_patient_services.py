from datetime import date, timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.utils import timezone

from patients import services as s
from patients.models import (Patient, PatientAllergy, PatientChangeRequest, PatientConsent, PatientDeath,
                             PatientProfile, PatientStatusChange, PossibleDuplicate)
from access.testing import make_staff
from tests.helpers import staff_member

ADULT = date(1990, 1, 12)
MINOR = timezone.localdate() - timedelta(days=365 * 10)
CONSENT = {"given_by_name": "Mary Wanjiru", "relationship": "MOTHER", "identification": "ID 1234"}


def _user(email, role):
    from staff.models import User
    existing = User.objects.filter(email=email).first()
    return existing or staff_member(email, role).user


def reception():
    return _user("rec@hcms.test", "RECEPTION")


def doctor():
    return _user("doc@hcms.test", "DOCTOR")


class FormatAndRulesTests(TestCase):
    def test_hospital_number_keeps_dob_in_the_format(self):
        self.assertEqual(s.format_hospital_number(123, date(2005, 1, 12)), "000123#12012005")

    def test_phone_normalises_local_and_international(self):
        self.assertEqual(s.normalise_phone("0712 345 678"), "+254712345678")
        self.assertEqual(s.normalise_phone("+254 712 345 678"), "+254712345678")

    def test_phone_too_short_is_rejected(self):
        with self.assertRaises(ValidationError):
            s.normalise_phone("123")

    def test_dob_in_future_rejected(self):
        with self.assertRaises(ValidationError):
            s.check_dob(timezone.localdate() + timedelta(days=1))

    def test_dob_before_limit_rejected(self):
        with self.assertRaises(ValidationError):
            s.check_dob(date(1800, 1, 1))

    def test_adult_boundary_is_eighteen(self):
        today = date(2026, 11, 30)
        self.assertTrue(s.is_minor(date(2008, 12, 1), today))
        self.assertFalse(s.is_minor(date(2008, 11, 30), today))


class RegistrationTests(TestCase):
    def register(self, user, **kw):
        data = dict(first_name="Jane", last_name="Doe", sex="F", date_of_birth=ADULT, phone="0712345678")
        data.update(kw)
        return s.create_patient(user, **data)

    def test_registration_issues_hospital_number_and_profile(self):
        p = self.register(reception())
        self.assertRegex(p.hospital_number, r"^\d{6}#12011990$")
        self.assertEqual(s.current_profile(p).first_name, "Jane")

    def test_clinical_roles_cannot_register(self):
        with self.assertRaises(PermissionDenied):
            self.register(doctor())

    def test_exact_match_blocks_until_override(self):
        first = self.register(reception())
        with self.assertRaises(s.DuplicateFound):
            self.register(reception())
        dup = self.register(reception(), override=True, override_reason="Different person, same name")
        self.assertNotEqual(dup.pk, first.pk)
        flag = PossibleDuplicate.objects.get(patient=dup)
        self.assertEqual(flag.status, "OPEN")
        self.assertEqual(flag.candidate_ids, [str(first.pk)])

    def test_override_without_reason_refused(self):
        self.register(reception())
        with self.assertRaises(ValidationError):
            self.register(reception(), override=True, override_reason="  ")

    def test_minor_needs_consent_at_registration(self):
        with self.assertRaises(s.ConsentRequired):
            self.register(reception(), date_of_birth=MINOR)
        p = self.register(reception(), date_of_birth=MINOR, consent=CONSENT)
        self.assertTrue(s.has_current_consent(p))

    def test_triage_blocked_for_minor_without_consent(self):
        p = self.register(reception(), date_of_birth=MINOR, consent=CONSENT)
        PatientConsent.objects.create(patient=p, status="WITHDRAWN", given_by_name="x",
                                      relationship="MOTHER", identification="x", recorded_by=reception(),
                                      reason="Withdrawn")
        with self.assertRaises(s.ConsentRequired):
            s.require_triage_consent(p)

    def test_candidate_search_finds_partial_names_and_phone(self):
        p = self.register(reception())
        hits = s.find_candidates(first_name="Jan", last_name="Doe", phone="0712345678")
        self.assertEqual(hits[0]["patient_id"], str(p.pk))
        self.assertFalse(hits[0]["exact"])  # no DOB given, so not an exact match
        self.assertIn("phone", hits[0]["matched"])


class CorrectionTests(TestCase):
    def setUp(self):
        self.p = RegistrationTests().register(reception())
        self.number = self.p.hospital_number

    def test_correction_creates_a_new_row_and_keeps_old_number(self):
        admin = make_staff(admin=True)
        s.correct_profile(admin, self.p, first_name="Janet", last_name="Doe", sex="F",
                          date_of_birth=date(1990, 1, 13), reason="Typo in DOB")
        self.assertEqual(self.p.profiles.count(), 2)
        self.assertEqual(s.current_profile(self.p).date_of_birth, date(1990, 1, 13))
        self.p.refresh_from_db()
        self.assertEqual(self.p.hospital_number, self.number)

    def test_reception_cannot_correct(self):
        with self.assertRaises(PermissionDenied):
            s.correct_profile(reception(), self.p, first_name="A", last_name="B", sex="F",
                              date_of_birth=ADULT, reason="x")

    def test_void_needs_reason_and_admin(self):
        with self.assertRaises(PermissionDenied):
            s.set_status(reception(), self.p, "VOIDED", "dup")
        with self.assertRaises(ValidationError):
            s.set_status(make_staff(admin=True), self.p, "VOIDED", "")
        s.set_status(make_staff(admin=True), self.p, "VOIDED", "Created in error")
        self.assertEqual(s.current_status(self.p), "VOIDED")
        self.assertEqual(self.p.status_changes.count(), 2)

    def test_voided_record_cannot_be_corrected(self):
        s.set_status(make_staff(admin=True), self.p, "VOIDED", "Created in error")
        with self.assertRaises(ValidationError):
            s.correct_profile(make_staff(admin=True), self.p, first_name="A", last_name="B", sex="F",
                              date_of_birth=ADULT, reason="x")


class AllergyAndDeathTests(TestCase):
    def setUp(self):
        self.p = RegistrationTests().register(reception())

    def test_allergy_only_by_clinical_roles(self):
        with self.assertRaises(PermissionDenied):
            s.record_allergy(reception(), self.p, substance="Penicillin", category="DRUG", severity="SEVERE")
        a = s.record_allergy(doctor(), self.p, substance="Penicillin", category="DRUG", severity="SEVERE")
        s.change_allergy_status(doctor(), a, "RESOLVED", "Desensitised")
        self.assertEqual(a.statuses.count(), 2)
        self.assertEqual(s.allergy_status(a), "RESOLVED")

    def test_death_needs_second_person(self):
        requester = doctor()
        req = s.request_death(requester, self.p, deceased_on=timezone.localdate())
        with self.assertRaises(PermissionDenied):
            s.decide_death(requester, req, approve=True)
        approver = make_staff(admin=True)
        s.decide_death(approver, req, approve=True)
        self.assertTrue(PatientDeath.objects.filter(patient=self.p).exists())

    def test_rejected_death_is_kept_and_not_applied(self):
        req = s.request_death(doctor(), self.p, deceased_on=timezone.localdate())
        with self.assertRaises(ValidationError):
            s.decide_death(make_staff(admin=True), req, approve=False, reason="")
        s.decide_death(make_staff(admin=True), req, approve=False, reason="Wrong patient")
        req.refresh_from_db()
        self.assertEqual(req.status, "REJECTED")
        self.assertEqual(req.decision_reason, "Wrong patient")
        self.assertFalse(PatientDeath.objects.filter(patient=self.p).exists())

    def test_reception_cannot_request_death(self):
        with self.assertRaises(PermissionDenied):
            s.request_death(reception(), self.p, deceased_on=timezone.localdate())
