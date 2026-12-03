from datetime import date

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse

import patients.services as ps
from clocking.models import ShiftSession
from doctors_portal import services as d
from doctors_portal.models import NoteTemplate, Referral
from notifications.models import Notification
from rules import Role
from tests.helpers import staff_member
from triage import services as t
from triage.models import QueueEntry

VITALS = {"temperature_c": "36.8", "pulse_bpm": "80", "systolic_mmhg": "120", "diastolic_mmhg": "80",
          "respiratory_rate": "16", "spo2_percent": "98"}


class DoctorStep3Tests(TestCase):
    def setUp(self):
        self.reception = staff_member("rec@hospital.local", Role.RECEPTION).user
        self.nurse = staff_member("nurse@hospital.local", Role.TRIAGE_NURSE).user
        self.doctor = staff_member("doc@hospital.local", Role.DOCTOR).user
        self.other_doctor = staff_member("doc2@hospital.local", Role.DOCTOR).user
        for doc in (self.doctor, self.other_doctor):
            ShiftSession.objects.create(staff=doc.staff_profile, role=Role.DOCTOR, status="OPEN")
        self.patient = ps.create_patient(self.reception, first_name="Ann", last_name="Wanjiru", sex="F",
                                         date_of_birth=date(1990, 1, 1))
        self.enc = t.open_encounter(self.reception, self.patient, encounter_type="EMERGENCY", chief_complaint="Fall")
        t.record_triage(self.nurse, self.enc, dict(VITALS, priority="2", doctor=str(self.doctor.pk)))
        t.call_next(self.doctor, self.doctor)
        self.entry = QueueEntry.objects.get(encounter=self.enc)

    def test_referral_moves_the_visit_and_notifies_the_new_doctor(self):
        d.refer(self.doctor, self.entry, self.other_doctor, "Needs orthopaedic review")
        self.entry.refresh_from_db()
        self.assertEqual((self.entry.doctor, self.entry.status), (self.other_doctor, "WAITING"))
        self.assertEqual(Referral.objects.get().reason, "Needs orthopaedic review")
        self.assertTrue(Notification.objects.filter(recipient=self.other_doctor, kind="REFERRAL").exists())

    def test_referred_away_doctor_loses_access(self):
        d.refer(self.doctor, self.entry, self.other_doctor, "Specialist needed")
        with self.assertRaises(PermissionDenied):
            d.assigned_entry(self.doctor, self.enc)

    def test_referral_needs_reason_and_a_doctor_on_duty(self):
        with self.assertRaises(ValidationError):
            d.refer(self.doctor, self.entry, self.other_doctor, " ")
        with self.assertRaises(ValidationError):
            d.refer(self.doctor, self.entry, self.doctor, "same doctor")
        with self.assertRaises(ValidationError):
            d.refer(self.doctor, self.entry, self.reception, "not a doctor")

    def test_note_search_matches_any_field(self):
        d.add_note(self.doctor, self.entry, complaint="Fall", examination="Swollen ankle", diagnosis="Sprain", plan="Rest")
        from doctors_portal.models import ClinicalNote
        qs = ClinicalNote.objects.all()
        self.assertEqual(d.search_notes(qs, "swollen").count(), 1)
        self.assertEqual(d.search_notes(qs, "fracture").count(), 0)
        self.assertEqual(d.search_notes(qs, "").count(), 1)

    def test_note_pdf_is_a_pdf_for_the_treating_doctor_only(self):
        note = d.add_note(self.doctor, self.entry, complaint="Fall", examination="", diagnosis="Sprain", plan="Rest")
        self.client.force_login(self.doctor)
        response = self.client.get(reverse("doctors_portal:note_pdf", args=[note.pk]))
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF"))
        self.client.force_login(self.other_doctor)
        response = self.client.get(reverse("doctors_portal:note_pdf", args=[note.pk]))
        self.assertNotEqual(response.status_code, 200)

    def test_handover_lists_todays_notes_once_per_visit(self):
        d.add_note(self.doctor, self.entry, complaint="Fall", examination="", diagnosis="Sprain", plan="Rest")
        d.add_note(self.doctor, self.entry, complaint="Fall", examination="", diagnosis="Sprain, reviewed", plan="Rest")
        rows = d.handover_rows(self.doctor)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["note"].diagnosis, "Sprain, reviewed")

    def test_note_templates_list_active_only(self):
        NoteTemplate.objects.create(name="Fall", diagnosis="Sprain")
        NoteTemplate.objects.create(name="Old", diagnosis="x", active=False)
        self.assertEqual([x["name"] for x in d.note_templates()], ["Fall"])
