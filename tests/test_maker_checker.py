from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

import patients.services as ps
import rules
from billing import services as b
from billing.models import ConsultationFee, RefundRequest
from rules import Role
from tests.helpers import staff_member
from triage import services as t
from clocking.models import ShiftSession

VITALS = {"temperature_c": "36.8", "pulse_bpm": "80", "systolic_mmhg": "120", "diastolic_mmhg": "80",
          "respiratory_rate": "16", "spo2_percent": "98"}


class MakerCheckerTests(TestCase):
    def setUp(self):
        self.reception = staff_member("rec@hospital.local", Role.RECEPTION).user
        self.nurse = staff_member("nurse@hospital.local", Role.TRIAGE_NURSE).user
        self.doctor = staff_member("doc@hospital.local", Role.DOCTOR).user
        self.billing = staff_member("bill@hospital.local", Role.BILLING).user
        self.admin = staff_member("adm@hospital.local", Role.ADMIN).user
        ShiftSession.objects.create(staff=self.doctor.staff_profile, role=Role.DOCTOR, status="OPEN")
        ConsultationFee.objects.update_or_create(encounter_type="ROUTINE",
                                                 defaults={"price": Decimal("500.00"), "active": True})
        patient = ps.create_patient(self.reception, first_name="Ann", last_name="Wanjiru", sex="F",
                                    date_of_birth=date(1990, 1, 1))
        enc = t.open_encounter(self.reception, patient, encounter_type="ROUTINE", chief_complaint="Check")
        t.record_triage(self.nurse, enc, dict(VITALS, priority="1", doctor=str(self.doctor.pk)))
        b.approve_charges(self.billing, enc)
        b.record_payment(self.billing, enc, amount="500.00", method="CASH")
        # The admin cancels the paid visit, so the admin is the person who asked for the refund.
        t.cancel_visit(self.admin, enc, reason="Wrong patient", method="CASH")
        self.enc = enc
        self.refund = RefundRequest.objects.get(encounter=enc)

    def test_requester_cannot_approve_by_default(self):
        with self.assertRaises(ValidationError):
            b.decide_refund(self.admin, self.refund, True)
        self.refund.refresh_from_db()
        self.assertEqual(self.refund.status, "PENDING")

    def test_requester_can_approve_when_the_setting_allows_it(self):
        with patch.dict(rules.rules.CHECKER, {"self_approval_allowed": True}):
            b.decide_refund(self.admin, self.refund, True)
        self.refund.refresh_from_db()
        self.assertEqual(self.refund.status, "APPROVED")

    def test_payout_needs_a_third_person_by_default(self):
        self.refund.refresh_from_db()
        self.refund.status = "APPROVED"
        self.refund.approved_by = self.billing
        self.refund.save(update_fields=["status", "approved_by"])
        with self.assertRaises(ValidationError):
            b.confirm_refund(self.admin, self.refund)

    def test_requester_can_pay_out_when_the_setting_allows_it(self):
        with patch.dict(rules.rules.CHECKER, {"self_approval_allowed": True}):
            b.decide_refund(self.admin, self.refund, True)
            b.confirm_refund(self.admin, self.refund)
        self.refund.refresh_from_db()
        self.assertEqual(self.refund.status, "PAID")

    def test_the_setting_is_on_the_settings_page_for_admins(self):
        self.assertIn("CHECKER", rules.editable_section_names())
        self.assertIn("self_approval_allowed", rules.editable_section("CHECKER")["fields"])
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("core:settings")), "Maker-checker")
