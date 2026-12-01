from datetime import date

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse

import patients.services as ps
from billing import services as b
from clocking.models import ShiftSession
from doctors_portal import services as d
from doctors_portal.models import ClinicalNote, ClinicalNoteAddendum
from rules import Role
from tests.helpers import staff_member
from triage import services as t
from triage.models import QueueEntry

VITALS = {"temperature_c": "36.8", "pulse_bpm": "80", "systolic_mmhg": "120", "diastolic_mmhg": "80",
          "respiratory_rate": "16", "spo2_percent": "98"}


class PortalTests(TestCase):
    def setUp(self):
        self.reception = staff_member("rec@hospital.local", Role.RECEPTION).user
        self.nurse = staff_member("nurse@hospital.local", Role.TRIAGE_NURSE).user
        self.doctor = staff_member("doc@hospital.local", Role.DOCTOR).user
        self.other_doctor = staff_member("doc2@hospital.local", Role.DOCTOR).user
        self.billing = staff_member("bill@hospital.local", Role.BILLING).user
        self.admin = staff_member("adm@hospital.local", Role.ADMIN).user
        for doc in (self.doctor, self.other_doctor):
            ShiftSession.objects.create(staff=doc.staff_profile, role=Role.DOCTOR, status="OPEN")
        self.patient = ps.create_patient(self.reception, first_name="Ann", last_name="Wanjiru", sex="F",
                                         date_of_birth=date(1990, 1, 1))
        self.enc = t.open_encounter(self.reception, self.patient, encounter_type="EMERGENCY", chief_complaint="Fall")
        t.record_triage(self.nurse, self.enc, dict(VITALS, priority="2", doctor=str(self.doctor.pk)))

    def called(self):
        return t.call_next(self.doctor, self.doctor)

    def test_call_next_takes_my_patient_and_opens_the_consultation(self):
        entry = self.called()
        self.assertEqual(entry.encounter, self.enc)
        self.assertEqual(entry.status, "IN_CONSULTATION")

    def test_note_needs_complaint_and_diagnosis(self):
        self.called()
        entry = QueueEntry.objects.get(encounter=self.enc)
        with self.assertRaises(ValidationError) as ctx:
            d.add_note(self.doctor, entry, complaint="", examination="", diagnosis="", plan="")
        self.assertIn("presenting_complaint", ctx.exception.message_dict)
        self.assertIn("diagnosis", ctx.exception.message_dict)

    def test_visit_cannot_complete_without_a_note(self):
        self.called()
        entry = QueueEntry.objects.get(encounter=self.enc)
        with self.assertRaises(ValidationError):
            d.complete(self.doctor, entry)
        d.add_note(self.doctor, entry, complaint="Fall", examination="Ankle swollen", diagnosis="Sprain", plan="Rest")
        d.complete(self.doctor, entry)
        entry.refresh_from_db()
        self.assertEqual(entry.status, "COMPLETED")

    def test_addendum_adds_to_the_note_and_leaves_it_unchanged(self):
        self.called()
        entry = QueueEntry.objects.get(encounter=self.enc)
        note = d.add_note(self.doctor, entry, complaint="Fall", examination="", diagnosis="Sprain", plan="")
        d.add_addendum(self.doctor, entry, note, "X-ray clear")
        note.refresh_from_db()
        self.assertEqual(note.diagnosis, "Sprain")
        self.assertEqual(ClinicalNoteAddendum.objects.get(note=note).text, "X-ray clear")

    def test_another_doctor_cannot_open_or_write_the_consultation(self):
        self.called()
        self.client.force_login(self.other_doctor)
        response = self.client.get(reverse("doctors_portal:consultation", args=[self.enc.pk]))
        self.assertEqual(response.status_code, 403)
        response = self.client.post(reverse("doctors_portal:add_note", args=[self.enc.pk]),
                                    {"presenting_complaint": "x", "diagnosis": "y"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(ClinicalNote.objects.count(), 0)

    def test_admin_and_billing_cannot_use_the_portal(self):
        for user in (self.admin, self.billing):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse("doctors_portal:dashboard")).status_code, 403, user.email)
            self.assertEqual(self.client.post(reverse("doctors_portal:call_next")).status_code, 403, user.email)

    def test_doctor_pages_render(self):
        self.client.force_login(self.doctor)
        self.assertEqual(self.client.get(reverse("doctors_portal:dashboard")).status_code, 200)
        self.called()
        response = self.client.get(reverse("doctors_portal:consultation", args=[self.enc.pk]))
        self.assertEqual(response.status_code, 200)

    def test_doctor_off_shift_cannot_call_patients(self):
        ShiftSession.objects.filter(staff__user=self.doctor).update(status="CLOSED")
        with self.assertRaises(t.FlowError):
            self.called()

    def test_receipt_shows_the_payment(self):
        b.approve_charges(self.billing, self.enc)
        payment = b.record_payment(self.billing, self.enc, amount="100", method="CASH")
        self.client.force_login(self.billing)
        response = self.client.get(reverse("billing:receipt", args=[payment.pk]))
        self.assertContains(response, payment.receipt_number)
        self.assertContains(response, "KES 100.00")

    def test_receipt_refused_to_reception(self):
        b.approve_charges(self.billing, self.enc)
        payment = b.record_payment(self.billing, self.enc, amount="100", method="CASH")
        self.client.force_login(self.reception)
        self.assertEqual(self.client.get(reverse("billing:receipt", args=[payment.pk])).status_code, 403)
