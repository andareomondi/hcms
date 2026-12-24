from datetime import date

from django.test import TestCase
from django.urls import reverse

from patients import services as s
from staff.models import User
from tests.helpers import staff_member

ADULT = date(1990, 1, 12)
NATIONAL_ID = "34987651"


class PatientFileUiTests(TestCase):
    def setUp(self):
        self.reception = staff_member("ui-rec@hcms.test", "RECEPTION").user
        self.patient = s.create_patient(
            self.reception, first_name="Amani", last_name="Otieno", sex="F", date_of_birth=ADULT,
            identifiers=[("NATIONAL_ID", NATIONAL_ID), ("BIRTH_CERTIFICATE", "")], phone="0712345678")
        self.client.force_login(self.reception)

    def test_detail_renders_identity_and_sections(self):
        r = self.client.get(reverse("patients:detail", args=[self.patient.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Otieno, Amani")
        self.assertContains(r, self.patient.hospital_number)
        for heading in ["Identifiers", "Contact", "Allergies", "Consent history", "Details history", "Status history"]:
            self.assertContains(r, heading)
        self.assertContains(r, reverse("patients:print_file", args=[self.patient.pk]))

    def test_file_renders_identity_and_relatives(self):
        r = self.client.get(reverse("patients:file", args=[self.patient.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Otieno, Amani")
        self.assertContains(r, self.patient.hospital_number)
        self.assertContains(r, "Relatives and contacts")

    def test_national_id_not_in_full_without_reveal(self):
        r = self.client.get(reverse("patients:detail", args=[self.patient.pk]))
        self.assertNotContains(r, NATIONAL_ID)
        self.assertContains(r, reverse("patients:reveal_national_id", args=[self.patient.pk]))
        f = self.client.get(reverse("patients:file", args=[self.patient.pk]))
        self.assertNotContains(f, NATIONAL_ID)
        h = self.client.get(reverse("patients:home"))
        self.assertNotContains(h, NATIONAL_ID)

    def test_reveal_returns_value_and_is_audited(self):
        from core.models import AuditEvent
        r = self.client.post(reverse("patients:reveal_national_id", args=[self.patient.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, NATIONAL_ID)
        self.assertTrue(AuditEvent.objects.filter(action="patient.national_id_revealed").exists())

    def test_reveal_refuses_get(self):
        r = self.client.get(reverse("patients:reveal_national_id", args=[self.patient.pk]))
        self.assertEqual(r.status_code, 405)

    def test_user_without_patient_view_gets_403(self):
        outsider = User.objects.create_user(email="ui-none@hcms.test", password="pass-12345-ok",
                                            first_name="No", last_name="Role")
        self.client.force_login(outsider)
        for name in ["patients:detail", "patients:file"]:
            self.assertEqual(self.client.get(reverse(name, args=[self.patient.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("patients:reveal_national_id", args=[self.patient.pk])).status_code, 403)
