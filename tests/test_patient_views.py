import json
from datetime import date

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from access.testing import make_staff
from patients import services as s
from patients.models import Patient, PatientChangeRequest, PossibleDuplicate
from tests.helpers import staff_member

ADULT = date(1990, 1, 12)


def reception_user():
    from staff.models import User
    return User.objects.filter(email="rec@hcms.test").first() or staff_member("rec@hcms.test", "RECEPTION").user


def doctor_user():
    from staff.models import User
    return User.objects.filter(email="doc@hcms.test").first() or staff_member("doc@hcms.test", "DOCTOR").user


def new_patient(user=None, **kw):
    data = dict(first_name="Jane", last_name="Doe", sex="F", date_of_birth=ADULT, phone="0712345678")
    data.update(kw)
    return s.create_patient(user or reception_user(), **data)


POST_FORM = {"first_name": "Jane", "last_name": "Doe", "sex": "F", "date_of_birth": "1990-01-12",
             "national_id": "", "birth_certificate": "", "passport": "", "phone": "0712345678",
             "consent_name": "", "consent_relationship": "", "consent_identification": ""}


class RegisterViewTests(TestCase):
    def setUp(self):
        self.user = reception_user()
        self.client.force_login(self.user)

    def test_reception_can_open_and_register(self):
        self.assertEqual(self.client.get(reverse("patients:register")).status_code, 200)
        r = self.client.post(reverse("patients:register"), POST_FORM)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Patient.objects.count(), 1)

    def test_duplicate_shows_match_and_blocks_save(self):
        new_patient(self.user)
        r = self.client.post(reverse("patients:register"), POST_FORM)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Patient.objects.count(), 1)
        self.assertTrue(r.context["candidates"])

    def test_override_creates_patient_and_flags_duplicate(self):
        new_patient(self.user)
        data = dict(POST_FORM, override="on", override_reason="Different person, same name")
        self.client.post(reverse("patients:register"), data)
        self.assertEqual(Patient.objects.count(), 2)
        self.assertEqual(PossibleDuplicate.objects.filter(status="OPEN").count(), 1)

    def test_clinical_role_cannot_register(self):
        self.client.force_login(doctor_user())
        self.assertEqual(self.client.get(reverse("patients:register")).status_code, 403)

    def test_match_endpoint_returns_json_and_creates_nothing(self):
        new_patient(self.user)
        r = self.client.get(reverse("patients:match"), {"first_name": "Jane", "last_name": "Doe", "dob": "1990-01-12"})
        data = json.loads(r.content)
        self.assertTrue(data["candidates"][0]["exact"])
        self.assertEqual(Patient.objects.count(), 1)

    def test_partial_phone_does_not_crash_match(self):
        r = self.client.get(reverse("patients:match"), {"phone": "07"})
        self.assertEqual(r.status_code, 200)


class DetailActionTests(TestCase):
    def setUp(self):
        self.user = reception_user()
        self.patient = new_patient(self.user)
        self.client.force_login(self.user)
        self.url = reverse("patients:detail_action", args=[self.patient.pk])

    def test_reception_cannot_correct(self):
        r = self.client.post(self.url, {"action": "correct_phone", "value": "0700000000", "reason": "typo"})
        self.assertEqual(r.status_code, 403)

    def test_void_hidden_from_reception_form(self):
        detail = self.client.get(reverse("patients:detail", args=[self.patient.pk]))
        self.assertNotIn("VOIDED", [o[0] for o in detail.context["status_options"]])

    def test_admin_voids_and_voided_record_is_hidden_from_reception(self):
        admin = make_staff(admin=True)
        self.client.force_login(admin)
        self.client.post(self.url, {"action": "set_status", "status": "VOIDED", "reason": "Created in error"})
        self.assertEqual(s.current_status(self.patient), "VOIDED")
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("patients:detail", args=[self.patient.pk])).status_code, 404)

    def test_doctor_records_allergy(self):
        doc = doctor_user()
        self.client.force_login(doc)
        self.client.post(self.url, {"action": "add_allergy", "substance": "Penicillin", "category": "DRUG",
                                    "severity": "SEVERE", "reaction": "Rash"})
        self.assertEqual(self.patient.allergies.count(), 1)

    def test_death_request_then_second_approver(self):
        self.client.force_login(doctor_user())
        self.client.post(self.url, {"action": "request_death", "deceased_on": timezone.localdate().isoformat(),
                                    "place": "Ward 2", "cause": ""})
        change = PatientChangeRequest.objects.get(patient=self.patient, change_type="DEATH")
        admin = make_staff(admin=True)
        self.client.force_login(admin)
        r = self.client.post(reverse("patients:decide_death", args=[change.pk]), {"decision": "approve"})
        self.assertEqual(r.status_code, 302)
        change.refresh_from_db()
        self.assertEqual(change.status, "APPROVED")


class PagesTests(TestCase):
    def test_pages_render_for_admin(self):
        admin = make_staff(admin=True)
        self.client.force_login(admin)
        p = new_patient(admin)
        for name, args in [("patients:home", []), ("patients:overview", []), ("patients:manage", []),
                           ("patients:approvals", []), ("patients:detail", [p.pk])]:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200, name)

    def test_approvals_forbidden_for_reception(self):
        self.client.force_login(reception_user())
        self.assertEqual(self.client.get(reverse("patients:approvals")).status_code, 403)
