"""Doctor flow: assignment notice, pausing a consultation while results are pending, the results-back notice,
resume rules, the external purchase tab, and the six-box sign-in code page."""
from datetime import date

from django.core.exceptions import PermissionDenied, ValidationError
from django.template.loader import render_to_string
from django.urls import reverse

import patients.services as ps
from access.forms import CodeForm
from lab import services as lab
from notifications.models import Notification
from rules import NotifKind, Role
from tests.helpers import settle, staff_member
from tests.test_clinical_modules import VITALS, Base
from triage import services as t
from triage.models import QueueEntry


class DoctorFlowTests(Base):
    def setUp(self):
        super().setUp()
        self.supervisor = staff_member("sup@hospital.local", Role.LAB_SUPERVISOR).user
        self.tech = staff_member("tech@hospital.local", Role.LAB_TECHNICIAN).user
        self.hb = lab.save_test(self.supervisor, {"code": "HB", "name": "Haemoglobin", "unit": "g/dL",
                                                  "active": True, "price": "300.00"})

    def second_patient(self):
        patient = ps.create_patient(self.reception, first_name="Bo", last_name="Kamau", sex="M",
                                    date_of_birth=date(1985, 5, 5))
        enc = t.open_encounter(self.reception, patient, encounter_type="EMERGENCY", chief_complaint="Cough")
        t.record_triage(self.triage_nurse, enc, dict(VITALS, priority="2", doctor=str(self.doctor.pk)))
        return enc

    def order_hb(self):
        return lab.order_test(self.doctor, self.enc, self.hb)

    def release_hb(self, order):
        settle(self.billing_officer, self.enc)
        lab.collect(self.nurse, order)
        lab.receive(self.tech, order)
        lab.enter_result(self.tech, order, "14.2")
        lab.submit_report(self.tech, order, "Haemoglobin is within the reference range on this sample. "
                                            "No further laboratory action is needed for this result today.")
        lab.verify(self.supervisor, order)
        return lab.release(self.supervisor, order)

    # Assignment notice
    def test_doctor_is_told_when_a_patient_is_assigned(self):
        self.assertTrue(Notification.objects.filter(recipient=self.doctor, kind=NotifKind.PATIENT_ASSIGNED).exists())
        self.assertFalse(Notification.objects.filter(recipient=self.other_doctor,
                                                     kind=NotifKind.PATIENT_ASSIGNED).exists())

    # Pausing
    def test_pause_frees_the_doctor_for_the_next_patient(self):
        entry = self.consulting()
        self.order_hb()
        t.pause_for_results(self.doctor, entry)
        entry.refresh_from_db()
        self.assertEqual(entry.status, "ON_HOLD")
        self.assertIsNotNone(entry.held_at)
        second = self.second_patient()
        taken = t.call_next(self.doctor, self.doctor)
        self.assertEqual(taken.encounter, second)

    def test_pause_needs_a_pending_lab_or_scan(self):
        entry = self.consulting()
        with self.assertRaises(ValidationError):
            t.pause_for_results(self.doctor, entry)

    def test_only_the_assigned_doctor_can_pause(self):
        entry = self.consulting()
        self.order_hb()
        with self.assertRaises(PermissionDenied):
            t.pause_for_results(self.other_doctor, entry)

    # Results back and resuming
    def test_results_back_tell_the_doctor_and_resume_then_complete(self):
        entry = self.consulting()
        order = self.order_hb()
        t.pause_for_results(self.doctor, entry)
        self.release_hb(order)
        entry.refresh_from_db()
        self.assertIsNotNone(entry.results_ready_at)
        self.assertEqual(entry.status, "ON_HOLD", "nothing resumes without the doctor")
        self.assertTrue(Notification.objects.filter(recipient=self.doctor, kind=NotifKind.RESULTS_READY).exists())
        t.resume(self.doctor, entry)
        entry.refresh_from_db()
        self.assertEqual(entry.status, "IN_CONSULTATION")
        t.complete(self.doctor, entry)
        entry.refresh_from_db()
        self.assertEqual(entry.status, "COMPLETED")

    def test_resume_is_refused_while_results_are_pending(self):
        entry = self.consulting()
        self.order_hb()
        t.pause_for_results(self.doctor, entry)
        with self.assertRaises(ValidationError):
            t.resume(self.doctor, entry)

    def test_resume_is_refused_while_another_consultation_is_open(self):
        entry = self.consulting()
        order = self.order_hb()
        t.pause_for_results(self.doctor, entry)
        self.release_hb(order)
        self.second_patient()
        t.call_next(self.doctor, self.doctor)
        with self.assertRaises(ValidationError):
            t.resume(self.doctor, entry)

    # Pages
    def test_dashboard_lists_the_paused_patient(self):
        entry = self.consulting()
        self.order_hb()
        t.pause_for_results(self.doctor, entry)
        self.client.force_login(self.doctor)
        response = self.client.get(reverse("doctors_portal:dashboard"))
        self.assertContains(response, "Paused for results")

    def test_consultation_offers_pause_and_the_external_purchase_tab(self):
        self.consulting()
        self.order_hb()
        self.client.force_login(self.doctor)
        response = self.client.get(reverse("doctors_portal:consultation", args=[self.enc.pk]))
        self.assertContains(response, "Pause until results are back")
        self.assertContains(response, "🛒 External purchase")
        self.assertNotContains(response, "not yet available")


class SignInCodeBoxesTests(Base):
    def test_code_page_has_six_boxes_and_one_submitted_field(self):
        html = render_to_string("access/otp.html", {"form": CodeForm(), "next": "/", "first_time": False})
        self.assertEqual(html.count('class="otp-box"'), 6)
        self.assertIn('name="code"', html)
        self.assertIn("js/otp_inputs.js", html)
