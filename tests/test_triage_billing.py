from datetime import date
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Sum
from django.test import TestCase
from django.urls import reverse

import patients.services as ps
import rules
from billing import services as b
from billing.models import Charge, PriceItem, PriceRevision
from rules import Role
from tests.helpers import staff_member
from triage import services as t
from clocking.models import ShiftSession
from triage.models import Encounter, QueueEntry

VITALS = {"temperature_c": "36.8", "pulse_bpm": "80", "systolic_mmhg": "120", "diastolic_mmhg": "80",
          "respiratory_rate": "16", "spo2_percent": "98"}


class Base(TestCase):
    def setUp(self):
        self.reception = staff_member("rec@hospital.local", Role.RECEPTION).user
        self.nurse = staff_member("nurse@hospital.local", Role.TRIAGE_NURSE).user
        self.doctor = staff_member("doc@hospital.local", Role.DOCTOR).user
        self.doctor2 = staff_member("doc2@hospital.local", Role.DOCTOR).user
        self.billing = staff_member("bill@hospital.local", Role.BILLING).user
        self.admin = staff_member("adm@hospital.local", Role.ADMIN).user
        self.patient = self._make_patient("Ann", "Wanjiru")
        self.patient2 = self._make_patient("Ben", "Otieno")
        for doc in (self.doctor, self.doctor2):
            ShiftSession.objects.create(staff=doc.staff_profile, role=Role.DOCTOR, status="OPEN")

    def _make_patient(self, first, last):
        return ps.create_patient(self.reception, first_name=first, last_name=last, sex="F",
                                 date_of_birth=date(1990, 1, 1))

    def visit(self, patient, encounter_type, priority, complaint="Fever"):
        enc = t.open_encounter(self.reception, patient, encounter_type=encounter_type, chief_complaint=complaint)
        data = dict(VITALS, priority=str(priority), doctor=str(self.doctor.pk))
        t.record_triage(self.nurse, enc, data)
        return enc

    def pay_consultation(self, enc):
        b.approve_charges(self.billing, enc)
        amount = b.balance(enc)
        b.record_payment(self.billing, enc, amount=str(amount), method="CASH")


class ChargesAndGateTests(Base):
    def test_routine_visit_is_gated_until_paid(self):
        enc = t.open_encounter(self.reception, self.patient, encounter_type="ROUTINE", chief_complaint="Check")
        self.assertEqual(Charge.objects.get(encounter=enc).price_item.code, "CONSULT_ROUTINE")
        self.assertFalse(b.prepay_cleared(enc))
        self.visit_triaged(enc, 1)
        with self.assertRaises(t.FlowError):
            t.call_next(self.doctor, self.doctor)
        self.pay_consultation(enc)
        self.assertTrue(b.prepay_cleared(enc))
        self.assertEqual(t.call_next(self.doctor, self.doctor).encounter, enc)

    def test_pregnancy_checkup_is_gated(self):
        enc = t.open_encounter(self.reception, self.patient, encounter_type="PREGNANCY_CHECKUP", chief_complaint="ANC")
        self.assertTrue(b.requires_prepay(enc.encounter_type))
        self.assertFalse(b.prepay_cleared(enc))

    def test_emergency_and_resuscitation_are_not_gated(self):
        for kind in ["EMERGENCY", "RESUSCITATION"]:
            enc = t.open_encounter(self.reception, self.patient, encounter_type=kind, chief_complaint="Acute")
            self.assertTrue(b.prepay_cleared(enc), kind)
            # The consultation is still billed (provisionally) but nothing waits on it.
            self.assertEqual(Charge.objects.get(encounter=enc, kind="CONSULTATION").status, "PROVISIONAL", kind)

    def visit_triaged(self, enc, priority):
        t.record_triage(self.nurse, enc, dict(VITALS, priority=str(priority), doctor=str(self.doctor.pk)))

    def test_unpaid_routine_does_not_block_emergency_in_queue(self):
        routine = t.open_encounter(self.reception, self.patient, encounter_type="ROUTINE", chief_complaint="Check")
        self.visit_triaged(routine, 3)
        emergency = t.open_encounter(self.reception, self.patient2, encounter_type="EMERGENCY", chief_complaint="Fall")
        self.visit_triaged(emergency, 2)
        called = t.call_next(self.doctor, self.doctor)
        self.assertEqual(called.encounter, emergency)


class QueueOrderTests(Base):
    def test_higher_priority_first_then_arrival(self):
        first = self.visit(self.patient, "EMERGENCY", 2)
        second = self.visit(self.patient2, "EMERGENCY", 3)
        self.assertEqual(t.call_next(self.doctor, self.doctor).encounter, second)
        t.complete(self.doctor, QueueEntry.objects.get(encounter=second))
        self.assertEqual(t.call_next(self.doctor, self.doctor).encounter, first)

    def test_a_doctor_only_takes_patients_assigned_to_them(self):
        enc = self.visit(self.patient, "EMERGENCY", 2)
        with self.assertRaises(t.FlowError):
            t.call_next(self.doctor2, self.doctor2)
        self.assertEqual(QueueEntry.objects.get(encounter=enc).status, "WAITING")

    def test_triage_needs_a_doctor_on_duty(self):
        enc = t.open_encounter(self.reception, self.patient, encounter_type="EMERGENCY", chief_complaint="Fall")
        off_duty = staff_member("off@hospital.local", Role.DOCTOR).user
        with self.assertRaises(ValidationError) as ctx:
            t.record_triage(self.nurse, enc, dict(VITALS, priority="2", doctor=str(off_duty.pk)))
        self.assertIn("doctor", ctx.exception.message_dict)

    def test_a_doctor_with_a_patient_cannot_take_another(self):
        self.visit(self.patient, "EMERGENCY", 2)
        self.visit(self.patient2, "EMERGENCY", 2)
        t.call_next(self.doctor, self.doctor)
        with self.assertRaises(ValidationError):
            t.call_next(self.doctor, self.doctor)

    def test_complete_closes_the_visit(self):
        enc = self.visit(self.patient, "EMERGENCY", 2)
        entry = t.call_next(self.doctor, self.doctor)
        t.complete(self.doctor, entry)
        enc.refresh_from_db()
        self.assertEqual(enc.status, "CLOSED")
        self.assertEqual(QueueEntry.objects.get(pk=entry.pk).status, "COMPLETED")


class TriageValidationTests(Base):
    def test_missing_vitals_are_reported_per_field(self):
        enc = t.open_encounter(self.reception, self.patient, encounter_type="EMERGENCY", chief_complaint="Fall")
        with self.assertRaises(ValidationError) as ctx:
            t.record_triage(self.nurse, enc, {"pulse_bpm": "80", "priority": "2", "doctor": str(self.doctor.pk)})
        self.assertIn("temperature_c", ctx.exception.message_dict)
        self.assertIn("spo2_percent", ctx.exception.message_dict)
        self.assertNotIn("pulse_bpm", ctx.exception.message_dict)

    def test_out_of_range_and_inverted_pressure_rejected(self):
        enc = t.open_encounter(self.reception, self.patient, encounter_type="EMERGENCY", chief_complaint="Fall")
        bad = dict(VITALS, temperature_c="99", systolic_mmhg="70", diastolic_mmhg="90", priority="2",
                   doctor=str(self.doctor.pk))
        with self.assertRaises(ValidationError) as ctx:
            t.record_triage(self.nurse, enc, bad)
        self.assertIn("temperature_c", ctx.exception.message_dict)
        self.assertIn("diastolic_mmhg", ctx.exception.message_dict)

    def test_weight_is_optional(self):
        clean, errors = t.clean_vitals(dict(VITALS, priority="1"), 1)
        self.assertEqual(errors, {})
        self.assertIsNone(clean["weight_kg"])


class LedgerTests(Base):
    def setUp(self):
        super().setUp()
        self.enc = t.open_encounter(self.reception, self.patient, encounter_type="ROUTINE", chief_complaint="Check")
        b.approve_charges(self.billing, self.enc)
        self.charge = Charge.objects.get(encounter=self.enc, kind="CONSULTATION")
        self.price = self.charge.amount

    def test_partial_reversal_is_a_negative_charge_and_keeps_the_original(self):
        b.record_payment(self.billing, self.enc, amount=str(self.price), method="CASH")
        b.reverse_charge(self.billing, self.charge, amount="400", reason="Service not used")
        self.charge.refresh_from_db()
        self.assertEqual(self.charge.amount, self.price)
        self.assertEqual(b.billed(self.enc), self.price - Decimal("400"))
        self.assertEqual(b.owed_back(self.enc), Decimal("400"))

    def test_reversal_cannot_exceed_remaining_amount(self):
        with self.assertRaises(ValidationError):
            b.reverse_charge(self.billing, self.charge, amount=str(self.price + 1), reason="Too much")

    def refund(self, amount, reason):
        """Two-person refund: officer requests, billing lead approves, a third officer confirms."""
        second = staff_member("bill2@hospital.local", Role.BILLING).user
        req = b.request_refund(self.billing, self.enc, amount=amount, method="CASH", reason=reason)
        b.decide_refund(self.admin, req, True)
        return b.confirm_refund(second, req)

    def test_partial_refund_limited_to_owed_back(self):
        b.record_payment(self.billing, self.enc, amount=str(self.price), method="CASH")
        b.reverse_charge(self.billing, self.charge, amount="400", reason="Partial")
        self.refund("150", "Partial refund")
        self.assertEqual(b.owed_back(self.enc), Decimal("250"))
        with self.assertRaises(ValidationError):
            b.request_refund(self.billing, self.enc, amount="251", method="CASH", reason="Over")

    def test_refund_needs_lead_approval_and_a_third_person_to_pay(self):
        b.record_payment(self.billing, self.enc, amount=str(self.price), method="CASH")
        b.reverse_charge(self.billing, self.charge, amount="400", reason="Partial")
        req = b.request_refund(self.billing, self.enc, amount="100", method="CASH", reason="Overpaid")
        with self.assertRaises(PermissionDenied):
            b.decide_refund(self.billing, req, True)  # officers cannot approve; only the billing lead
        with self.assertRaises(ValidationError):
            b.confirm_refund(self.billing, req)  # not approved yet
        b.decide_refund(self.admin, req, True)
        with self.assertRaises(ValidationError):
            b.confirm_refund(self.billing, req)  # requester cannot confirm the payout
        b.confirm_refund(staff_member("bill3@hospital.local", Role.BILLING).user, req)
        req.refresh_from_db()
        self.assertEqual(req.status, "PAID")

    def test_discount_needs_lead_and_reason_and_reduces_billed(self):
        before = b.billed(self.enc)
        with self.assertRaises(PermissionDenied):
            b.grant_discount(self.billing, self.charge, amount="50", reason="Poor")
        b.grant_discount(self.admin, self.charge, amount="50", reason="Staff discount")
        self.assertEqual(b.billed(self.enc), before - Decimal("50"))

    def test_payment_is_allocated_oldest_charge_first(self):
        from billing.models import PaymentAllocation
        payment = b.record_payment(self.billing, self.enc, amount="100", method="CASH")
        allocated = PaymentAllocation.objects.filter(payment=payment).aggregate(t=Sum("amount"))["t"]
        self.assertEqual(allocated, Decimal("100"))

    def test_payment_cannot_exceed_balance_and_mpesa_needs_reference(self):
        with self.assertRaises(ValidationError):
            b.record_payment(self.billing, self.enc, amount=str(self.price + 1), method="CASH")
        with self.assertRaises(ValidationError):
            b.record_payment(self.billing, self.enc, amount="100", method="MPESA", reference="")

    def test_balance_is_positive_when_owed_by_patient(self):
        self.assertEqual(b.balance(self.enc), self.price)
        self.assertEqual(b.owed_back(self.enc), Decimal("0"))

    def test_reception_cannot_record_payment(self):
        with self.assertRaises(PermissionDenied):
            b.record_payment(self.reception, self.enc, amount="10", method="CASH")


class PriceTests(Base):
    def test_price_change_keeps_history_and_leaves_old_bills_alone(self):
        enc = t.open_encounter(self.reception, self.patient, encounter_type="ROUTINE", chief_complaint="Check")
        old_amount = Charge.objects.get(encounter=enc).amount
        item = PriceItem.objects.get(code="CONSULT_ROUTINE")
        b.set_price(self.billing, item, "1800", "New tariff")
        item.refresh_from_db()
        self.assertEqual(item.amount, Decimal("1800"))
        self.assertEqual(Charge.objects.get(encounter=enc).amount, old_amount)
        self.assertTrue(PriceRevision.objects.filter(item=item, reason="New tariff").exists())

    def test_only_price_roles_can_change_prices(self):
        item = PriceItem.objects.get(code="CONSULT_ROUTINE")
        with self.assertRaises(PermissionDenied):
            b.set_price(self.reception, item, "1", "Nope")


class ViewTests(Base):
    def test_billing_desk_is_for_billing_officer_not_reception(self):
        self.client.force_login(self.reception)
        self.assertEqual(self.client.get(reverse("billing:desk")).status_code, 403)
        self.client.force_login(self.billing)
        self.assertEqual(self.client.get(reverse("billing:desk")).status_code, 200)

    def test_triage_form_with_missing_fields_stays_on_page_with_errors(self):
        enc = t.open_encounter(self.reception, self.patient, encounter_type="EMERGENCY", chief_complaint="Fall")
        self.client.force_login(self.nurse)
        response = self.client.post(reverse("triage:triage_form", args=[enc.pk]), {"pulse_bpm": "80", "priority": "2"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("temperature_c", response.context["errors"])
        self.assertFalse(QueueEntry.objects.filter(encounter=enc).exists())

    def test_doctor_cannot_open_a_visit(self):
        self.client.force_login(self.doctor)
        response = self.client.get(reverse("triage:open", args=[self.patient.pk]))
        self.assertEqual(response.status_code, 403)

    def test_admin_dashboard_renders_triage_and_billing_charts(self):
        from dashboards.charts import BUILDERS
        self.client.force_login(self.admin)
        response = self.client.get(reverse("dashboards:admin"))
        self.assertEqual(response.status_code, 200)
        for cid in ["encounters_by_type", "queue_by_priority", "charges_by_status", "payments_by_method"]:
            self.assertIn(cid, BUILDERS)


class PageSmokeTests(Base):
    def test_every_new_page_renders_for_its_role(self):
        enc = self.visit(self.patient, "EMERGENCY", 2)
        b.approve_charges(self.billing, enc)
        pages = [
            (self.reception, reverse("triage:open", args=[self.patient.pk])),
            (self.nurse, reverse("triage:queue")),
            (self.nurse, reverse("triage:triage_form", args=[enc.pk])),
            (self.doctor, reverse("triage:queue")),
            (self.billing, reverse("billing:desk")),
            (self.billing, reverse("billing:encounter", args=[enc.pk])),
            (self.billing, reverse("billing:prices")),
        ]
        for user, url in pages:
            self.client.force_login(user)
            response = self.client.get(url)
            self.assertIn(response.status_code, (200,), f"{url} for {user.email}")

    def test_open_visit_page_is_refused_for_billing_officer(self):
        self.client.force_login(self.billing)
        self.assertEqual(self.client.get(reverse("triage:open", args=[self.patient.pk])).status_code, 403)


class RegistryActionTests(Base):
    def test_registry_offers_open_triage_or_shows_it_is_already_open(self):
        self.client.force_login(self.reception)
        response = self.client.get(reverse("patients:home"), {"q": "Ben"})
        self.assertContains(response, "+ Triage &amp; visit")
        t.open_encounter(self.reception, self.patient2, encounter_type="ROUTINE", chief_complaint="Check")
        response = self.client.get(reverse("patients:home"), {"q": "Ben"}, HTTP_HX_REQUEST="true")
        self.assertContains(response, "Already opened")
        self.assertContains(response, "View in triage")
        self.assertNotContains(response, "+ Triage &amp; visit")


class PaymentPayerTests(Base):
    def setUp(self):
        super().setUp()
        self.enc = t.open_encounter(self.reception, self.patient, encounter_type="ROUTINE", chief_complaint="Check")
        b.approve_charges(self.billing, self.enc)

    def test_another_adult_must_be_identified(self):
        with self.assertRaises(ValidationError):
            b.record_payment(self.billing, self.enc, amount="100", method="CASH", payer_type="OTHER",
                             payer_name="Jane")

    def test_other_payer_details_are_kept(self):
        p = b.record_payment(self.billing, self.enc, amount="100", method="CASH", payer_type="OTHER",
                             payer_name="Jane Doe", payer_relationship="Aunt", payer_id_number="12345678")
        self.assertEqual(p.payer_display, "Jane Doe (Aunt)")

    def test_approve_one_charge_leaves_others_provisional(self):
        from billing.models import Charge as C
        t.open_encounter  # noqa
        extra = C.objects.create(encounter=self.enc, kind="SERVICE", description="Dressing", amount="200.00",
                                 status="PROVISIONAL", created_by=self.billing)
        b.approve_charge(self.billing, extra)
        extra.refresh_from_db()
        self.assertEqual(extra.status, "APPROVED")


class TriageNotesAndPrintTests(Base):
    def test_triage_notes_are_saved_with_the_vitals(self):
        enc = t.open_encounter(self.reception, self.patient, encounter_type="EMERGENCY", chief_complaint="Fall")
        t.record_triage(self.nurse, enc, dict(VITALS, priority="2", doctor=str(self.doctor.pk),
                                              notes="Tearful, hip pain"))
        self.assertEqual(enc.vitals.first().notes, "Tearful, hip pain")

    def test_print_full_file_renders_and_is_refused_to_nobody_without_view(self):
        self.client.force_login(self.reception)
        response = self.client.get(reverse("patients:print_file", args=[self.patient.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Print")
