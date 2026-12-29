from datetime import date
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse

import patients.services as ps
from billing.models import Charge
from clocking.models import ShiftSession
from doctors_portal import services as d
from lab import services as lab
from lab.models import LabOrder, LabResult, TestCatalogue
from rules import Role
from tests.helpers import settle, staff_member
from triage import services as t
from triage.models import QueueEntry
from tests.helpers import second_verifier

WRITTEN_REPORT = ("Haemoglobin is within the reference range on this sample. No further laboratory "
                  "action is needed; clinical correlation is advised.")

VITALS = {"temperature_c": "36.8", "pulse_bpm": "80", "systolic_mmhg": "120", "diastolic_mmhg": "80",
          "respiratory_rate": "16", "spo2_percent": "98"}


class LabTests(TestCase):
    def setUp(self):
        self.enterContext(second_verifier())
        self.reception = staff_member("rec@hospital.local", Role.RECEPTION).user
        self.nurse = staff_member("nurse@hospital.local", Role.TRIAGE_NURSE).user
        self.doctor = staff_member("doc@hospital.local", Role.DOCTOR).user
        self.other_doctor = staff_member("doc2@hospital.local", Role.DOCTOR).user
        self.tech = staff_member("tech@hospital.local", Role.LAB_TECHNICIAN).user
        self.supervisor = staff_member("sup@hospital.local", Role.LAB_SUPERVISOR).user
        self.admin = staff_member("adm@hospital.local", Role.ADMIN).user
        self.billing_officer = staff_member("bill@hospital.local", Role.BILLING).user
        for doc in (self.doctor, self.other_doctor):
            ShiftSession.objects.create(staff=doc.staff_profile, role=Role.DOCTOR, status="OPEN")
        self.patient = ps.create_patient(self.reception, first_name="Ann", last_name="Wanjiru", sex="F",
                                         date_of_birth=date(1990, 1, 1))
        self.enc = t.open_encounter(self.reception, self.patient, encounter_type="EMERGENCY", chief_complaint="Fall")
        t.record_triage(self.nurse, self.enc, dict(VITALS, priority="2", doctor=str(self.doctor.pk)))
        self.price = Decimal("300.00")
        self.hb = self._test(code="HB", name="Haemoglobin", ref_low="12", ref_high="16",
                             critical_low="7", critical_high="20", price=str(self.price))

    def _test(self, **over):
        data = {"code": "HB", "name": "Test", "unit": "g/dL", "active": True}
        data.update(over)
        return lab.save_test(self.supervisor, data)

    def _consulting(self):
        t.call_next(self.doctor, self.doctor)
        return QueueEntry.objects.get(encounter=self.enc)

    def _order(self, test=None):
        return lab.order_test(self.doctor, self.enc, test or self.hb)

    def _through(self, order, value="14.2"):
        settle(self.billing_officer, self.enc)
        lab.collect(self.nurse, order)
        lab.receive(self.tech, order)
        lab.enter_result(self.tech, order, value)
        lab.submit_report(self.tech, order, WRITTEN_REPORT)
        lab.verify(self.supervisor, order)
        return lab.release(self.supervisor, order)

    # Flags
    def test_flag_only_from_configured_limits(self):
        bare = self._test(code="X1", name="No limits")
        self.assertEqual(lab.compute_flag(bare, Decimal("5")), "NONE")
        self.assertEqual(lab.compute_flag(self.hb, Decimal("14")), "NORMAL")
        self.assertEqual(lab.compute_flag(self.hb, Decimal("11")), "LOW")
        self.assertEqual(lab.compute_flag(self.hb, Decimal("17")), "HIGH")
        self.assertEqual(lab.compute_flag(self.hb, Decimal("6")), "CRITICAL_LOW")
        self.assertEqual(lab.compute_flag(self.hb, Decimal("25")), "CRITICAL_HIGH")
        self.assertEqual(lab.compute_flag(self.hb, None), "NONE")

    # Catalogue
    def test_only_catalogue_holders_save_tests(self):
        with self.assertRaises(PermissionDenied):
            lab.save_test(self.tech, {"code": "Z", "name": "Z"})
        with self.assertRaises(PermissionDenied):
            lab.save_test(self.doctor, {"code": "Z", "name": "Z"})

    def test_catalogue_refuses_bad_ranges_and_duplicate_codes(self):
        with self.assertRaises(ValidationError) as ctx:
            lab.save_test(self.supervisor, {"code": "HB", "name": "Dup"})
        self.assertIn("code", ctx.exception.message_dict)
        with self.assertRaises(ValidationError) as ctx:
            lab.save_test(self.supervisor, {"code": "BAD", "name": "Bad", "ref_low": "9", "ref_high": "3"})
        self.assertIn("ref_high", ctx.exception.message_dict)

    def test_limits_changed_later_do_not_change_recorded_flags(self):
        order = self._order()
        self._through(order, "14")
        result = LabResult.objects.get(order=order)
        lab.save_test(self.supervisor, {"code": "HB", "name": "Haemoglobin", "ref_low": "20",
                                        "ref_high": "30", "price": str(self.price)}, test=self.hb)
        result.refresh_from_db()
        self.assertEqual(result.flag, "NORMAL")

    # Ordering
    def test_ordering_needs_a_price_and_creates_a_provisional_charge(self):
        unpriced = self._test(code="NP", name="No price")
        with self.assertRaises(ValidationError):
            lab.order_test(self.doctor, self.enc, unpriced)
        order = self._order()
        self.assertEqual(order.status, "ORDERED")
        self.assertEqual(order.charge.kind, "SERVICE")
        self.assertEqual(order.charge.status, "PROVISIONAL")
        self.assertEqual(order.charge.amount, Decimal("300.00"))

    def test_only_a_doctor_orders_tests(self):
        with self.assertRaises(PermissionDenied):
            lab.order_test(self.tech, self.enc, self.hb)

    def test_doctor_orders_only_during_their_own_consultation(self):
        self._consulting()
        d.order_lab(self.doctor, QueueEntry.objects.get(encounter=self.enc), self.hb)
        self.assertEqual(LabOrder.objects.filter(encounter=self.enc).count(), 1)
        with self.assertRaises(PermissionDenied):
            d.assigned_entry(self.other_doctor, self.enc)

    # Workflow
    def test_full_flow_releases_a_verified_result(self):
        order = self._order()
        self._through(order, "14.2")
        order.refresh_from_db()
        self.assertEqual(order.status, "RELEASED")
        result = LabResult.objects.get(order=order)
        self.assertEqual(result.flag, "NORMAL")
        self.assertEqual(result.verified_by, self.supervisor)

    def test_steps_must_follow_in_order(self):
        order = self._order()
        with self.assertRaises(ValidationError):
            lab.receive(self.tech, order)
        with self.assertRaises(ValidationError):
            lab.enter_result(self.tech, order, "14")

    def test_the_person_who_entered_cannot_verify(self):
        order = self._order()
        settle(self.billing_officer, self.enc)
        lab.collect(self.nurse, order)
        lab.receive(self.tech, order)
        lab.enter_result(self.supervisor, order, "14")
        lab.submit_report(self.tech, order, WRITTEN_REPORT)
        with self.assertRaises(ValidationError):
            lab.verify(self.supervisor, order)

    def test_technician_cannot_verify_or_amend(self):
        order = self._order()
        settle(self.billing_officer, self.enc)
        lab.collect(self.nurse, order)
        lab.receive(self.tech, order)
        lab.enter_result(self.tech, order, "14")
        with self.assertRaises(PermissionDenied):
            lab.verify(self.tech, order)

    def test_amendment_adds_a_version_and_needs_verifying_again(self):
        order = self._order()
        self._through(order, "14")
        lab.amend(self.supervisor, order, "11", "Transcription error on the sheet")
        order.refresh_from_db()
        self.assertEqual(order.status, "RESULTED")
        versions = list(LabResult.objects.filter(order=order).order_by("version"))
        self.assertEqual([v.value_text for v in versions], ["14", "11"])
        self.assertEqual(versions[1].flag, "LOW")
        self.assertIsNone(versions[1].verified_by)
        with self.assertRaises(ValidationError):
            lab.amend(self.supervisor, order, "11", "")

    def test_amendment_is_refused_for_a_technician(self):
        order = self._through(self._order(), "14")
        with self.assertRaises(PermissionDenied):
            lab.amend(self.tech, order, "11", "Reason")

    # Consultation gate
    def test_visit_cannot_complete_while_results_are_outstanding(self):
        entry = self._consulting()
        d.add_note(self.doctor, entry, complaint="Fall", examination="", diagnosis="Bruising", plan="")
        order = d.order_lab(self.doctor, entry, self.hb)
        with self.assertRaises(ValidationError):
            d.complete(self.doctor, entry)
        self._through(order, "14")
        d.complete(self.doctor, entry)
        entry.refresh_from_db()
        self.assertEqual(entry.status, "COMPLETED")

    # Money
    def test_ordered_test_is_billed_on_the_visit(self):
        from billing import services as billing
        before = billing.billed(self.enc)
        order = self._order()
        self.assertEqual(billing.billed(self.enc), before, "provisional charges are not billed until approved")
        billing.approve_charge(self.admin, order.charge)
        self.assertEqual(billing.billed(self.enc) - before, Decimal("300.00"))

    # Screens
    def test_worklist_and_catalogue_pages_respect_capabilities(self):
        self.client.force_login(self.tech)
        self.assertEqual(self.client.get(reverse("lab:worklist")).status_code, 200)
        self.assertEqual(self.client.get(reverse("lab:catalogue")).status_code, 403)
        self.client.force_login(self.supervisor)
        self.assertEqual(self.client.get(reverse("lab:catalogue")).status_code, 200)
        self.client.force_login(self.reception)
        self.assertEqual(self.client.get(reverse("lab:worklist")).status_code, 403)

    def test_doctor_sees_result_only_after_release(self):
        entry = self._consulting()
        order = d.order_lab(self.doctor, entry, self.hb)
        self.client.force_login(self.doctor)
        url = reverse("doctors_portal:consultation", args=[self.enc.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        settle(self.billing_officer, self.enc)
        lab.collect(self.nurse, order)
        lab.receive(self.tech, order)
        lab.enter_result(self.tech, order, "999")
        page = self.client.get(url).content.decode()
        self.assertNotIn(">999 <", page)
        lab.submit_report(self.tech, order, WRITTEN_REPORT)
        lab.verify(self.supervisor, order)
        lab.release(self.supervisor, order)
        self.assertContains(self.client.get(url), "999")
