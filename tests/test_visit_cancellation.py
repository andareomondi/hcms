from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

import patients.services as ps
from billing import services as b
from billing.models import Charge, ConsultationFee, RefundRequest
from rules import Role
from tests.helpers import staff_member
from triage import services as t
from triage.models import Encounter, QueueEntry
from clocking.models import ShiftSession

VITALS = {"temperature_c": "36.8", "pulse_bpm": "80", "systolic_mmhg": "120", "diastolic_mmhg": "80",
          "respiratory_rate": "16", "spo2_percent": "98"}


class CancelBase(TestCase):
    def setUp(self):
        self.reception = staff_member("rec@hospital.local", Role.RECEPTION).user
        self.nurse = staff_member("nurse@hospital.local", Role.TRIAGE_NURSE).user
        self.doctor = staff_member("doc@hospital.local", Role.DOCTOR).user
        self.billing = staff_member("bill@hospital.local", Role.BILLING).user
        self.admin = staff_member("adm@hospital.local", Role.ADMIN).user
        ShiftSession.objects.create(staff=self.doctor.staff_profile, role=Role.DOCTOR, status="OPEN")
        ConsultationFee.objects.update_or_create(encounter_type="ROUTINE",
                                                 defaults={"price": Decimal("500.00"), "active": True})
        self.patient = ps.create_patient(self.reception, first_name="Ann", last_name="Wanjiru", sex="F",
                                         date_of_birth=date(1990, 1, 1))

    def open_visit(self):
        return t.open_encounter(self.reception, self.patient, encounter_type="ROUTINE", chief_complaint="Check")

    def triaged_visit(self):
        enc = self.open_visit()
        t.record_triage(self.nurse, enc, dict(VITALS, priority="1", doctor=str(self.doctor.pk)))
        return enc


class CancelVisitTests(CancelBase):
    def test_unpaid_visit_is_cancelled_and_its_bill_voided(self):
        enc = self.triaged_visit()
        t.cancel_visit(self.reception, enc, reason="Patient left before being seen")
        enc.refresh_from_db()
        self.assertEqual(enc.status, "CANCELLED")
        self.assertEqual(enc.cancel_reason, "Patient left before being seen")
        self.assertEqual(enc.cancelled_by, self.reception)
        self.assertEqual(QueueEntry.objects.get(encounter=enc).status, "CANCELLED")
        self.assertEqual(Charge.objects.get(encounter=enc, kind="CONSULTATION").status, "VOIDED")
        self.assertFalse(RefundRequest.objects.filter(encounter=enc).exists())

    def test_visit_waiting_for_triage_can_be_cancelled(self):
        enc = self.open_visit()
        t.cancel_visit(self.reception, enc, reason="Booked in error")
        enc.refresh_from_db()
        self.assertEqual(enc.status, "CANCELLED")

    def test_a_reason_is_required(self):
        enc = self.open_visit()
        with self.assertRaises(ValidationError):
            t.cancel_visit(self.reception, enc, reason="   ")
        enc.refresh_from_db()
        self.assertEqual(enc.status, "OPEN")

    def test_paid_visit_reverses_the_bill_and_raises_a_refund_for_approval(self):
        enc = self.triaged_visit()
        b.approve_charges(self.billing, enc)
        b.record_payment(self.billing, enc, amount="500.00", method="CASH")
        t.cancel_visit(self.reception, enc, reason="Wrong patient", method="CASH")
        enc.refresh_from_db()
        self.assertEqual(enc.status, "CANCELLED")
        self.assertEqual(b.billed(enc), Decimal("0.00"))
        self.assertEqual(Charge.objects.get(encounter=enc, kind="CONSULTATION").status, "APPROVED")
        refund = RefundRequest.objects.get(encounter=enc)
        self.assertEqual(refund.status, "PENDING")
        self.assertEqual(refund.amount, Decimal("500.00"))
        self.assertEqual(refund.requested_by, self.reception)

    def test_paid_visit_needs_a_refund_method_and_stays_open_without_one(self):
        enc = self.triaged_visit()
        b.approve_charges(self.billing, enc)
        b.record_payment(self.billing, enc, amount="500.00", method="CASH")
        with self.assertRaises(ValidationError):
            t.cancel_visit(self.reception, enc, reason="Wrong patient")
        enc.refresh_from_db()
        self.assertEqual(enc.status, "OPEN")
        self.assertEqual(Charge.objects.get(encounter=enc, kind="CONSULTATION").status, "APPROVED")
        self.assertFalse(RefundRequest.objects.filter(encounter=enc).exists())

    def test_patient_in_consultation_cannot_be_cancelled(self):
        enc = self.triaged_visit()
        b.approve_charges(self.billing, enc)
        b.record_payment(self.billing, enc, amount=str(b.balance(enc)), method="CASH")
        t.call_next(self.doctor, self.doctor)
        with self.assertRaises(ValidationError):
            t.cancel_visit(self.reception, enc, reason="Changed mind")
        enc.refresh_from_db()
        self.assertEqual(enc.status, "OPEN")

    def test_nurse_without_the_capability_is_refused(self):
        enc = self.triaged_visit()
        self.client.force_login(self.nurse)
        response = self.client.post(reverse("triage:cancel", args=[enc.pk]), {"reason": "Nope"})
        self.assertEqual(response.status_code, 403)
        enc.refresh_from_db()
        self.assertEqual(enc.status, "OPEN")

    def test_reception_cancels_from_the_board(self):
        enc = self.triaged_visit()
        self.client.force_login(self.reception)
        response = self.client.post(reverse("triage:cancel", args=[enc.pk]),
                                    {"reason": "Duplicate registration", "method": ""})
        self.assertEqual(response.status_code, 302)
        enc.refresh_from_db()
        self.assertEqual(enc.status, "CANCELLED")

    def test_board_shows_cancel_control_only_to_those_who_can_cancel(self):
        enc = self.open_visit()
        self.client.force_login(self.reception)
        self.assertContains(self.client.get(reverse("triage:queue")), reverse("triage:cancel", args=[enc.pk]))
        self.client.force_login(self.nurse)
        self.assertNotContains(self.client.get(reverse("triage:queue")), reverse("triage:cancel", args=[enc.pk]))


class CancelModalAndRefundsPageTests(CancelBase):
    def paid_and_cancelled(self):
        enc = self.triaged_visit()
        b.approve_charges(self.billing, enc)
        b.record_payment(self.billing, enc, amount="500.00", method="CASH")
        t.cancel_visit(self.reception, enc, reason="Wrong patient", method="CASH")
        return enc

    def test_board_pauses_refresh_while_a_cancel_dialog_is_open(self):
        self.open_visit()
        self.client.force_login(self.reception)
        html = self.client.get(reverse("triage:queue")).content.decode()
        self.assertIn("data-modal-open", html)
        self.assertIn("[!document.body.hasAttribute", html)
        self.assertIn('role="dialog"', html)

    def test_refunds_page_is_closed_to_reception(self):
        self.client.force_login(self.reception)
        self.assertEqual(self.client.get(reverse("billing:refunds")).status_code, 403)

    def test_refunds_page_lists_requests_and_filters_by_status(self):
        self.paid_and_cancelled()
        self.client.force_login(self.billing)
        page = self.client.get(reverse("billing:refunds"))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Visit cancelled: Wrong patient")
        self.assertEqual(len(page.context["rows"].object_list), 1)
        approved = self.client.get(reverse("billing:refunds") + "?status=APPROVED")
        self.assertEqual(len(approved.context["rows"].object_list), 0)

    def test_admin_approves_from_the_refunds_page_and_returns_there(self):
        enc = self.paid_and_cancelled()
        refund = RefundRequest.objects.get(encounter=enc)
        self.client.force_login(self.admin)
        response = self.client.post(reverse("billing:action", args=[enc.pk]),
                                    {"action": "refund_approve", "refund_id": str(refund.pk), "next": "refunds"})
        self.assertRedirects(response, reverse("billing:refunds"), fetch_redirect_response=False)
        refund.refresh_from_db()
        self.assertEqual(refund.status, "APPROVED")

    def test_search_finds_the_refunds_screen(self):
        self.client.force_login(self.admin)
        data = self.client.get(reverse("global_search"), {"q": "refund"}).json()
        self.assertIn(reverse("billing:refunds"), [s["href"] for s in data["screens"]])
