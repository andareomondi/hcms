"""Consultation page: the reworked layout keeps every section and gates access on the server."""
from datetime import date

from django.test import TestCase
from django.urls import reverse

import patients.services as ps
from clocking.models import ShiftSession
from rules import Role
from tests.helpers import staff_member
from triage import services as t

VITALS = {"temperature_c": "36.8", "pulse_bpm": "80", "systolic_mmhg": "120", "diastolic_mmhg": "80",
          "respiratory_rate": "16", "spo2_percent": "98"}

SECTION_HEADINGS = [
    "Allergies", "Triage", "Record consultation note", "Clinical history",
    "Prescriptions", "Scans", "Laboratory", "Surgery", "Admission",
]


class ConsultationPageTests(TestCase):
    def setUp(self):
        self.reception = staff_member("rec@hospital.local", Role.RECEPTION).user
        self.nurse = staff_member("nurse@hospital.local", Role.TRIAGE_NURSE).user
        self.doctor = staff_member("doc@hospital.local", Role.DOCTOR).user
        self.admin = staff_member("adm@hospital.local", Role.ADMIN).user
        self.billing = staff_member("bill@hospital.local", Role.BILLING).user
        ShiftSession.objects.create(staff=self.doctor.staff_profile, role=Role.DOCTOR, status="OPEN")
        self.patient = ps.create_patient(self.reception, first_name="Ann", last_name="Wanjiru", sex="F",
                                         date_of_birth=date(1990, 1, 1))
        self.enc = t.open_encounter(self.reception, self.patient, encounter_type="EMERGENCY", chief_complaint="Fall")
        t.record_triage(self.nurse, self.enc, dict(VITALS, priority="2", doctor=str(self.doctor.pk)))
        t.call_next(self.doctor, self.doctor)
        self.url = reverse("doctors_portal:consultation", args=[self.enc.pk])

    def test_authorised_doctor_sees_sections_and_identity(self):
        self.client.force_login(self.doctor)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        for heading in SECTION_HEADINGS:
            self.assertIn(heading, html)
        self.assertIn("Wanjiru, Ann", html)
        self.assertIn("No allergies recorded.", html)
        self.assertIn("Complete &amp; close visit", html)
        self.assertIn("+ Prescribe", html)

    def test_abnormal_lab_alert_context_is_passed(self):
        self.client.force_login(self.doctor)
        response = self.client.get(self.url)
        self.assertEqual(list(response.context["abnormal_lab"]), [])

    def test_non_doctors_get_403(self):
        for user in (self.admin, self.billing, self.reception):
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.url).status_code, 403, user.email)
