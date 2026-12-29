"""Gates added for the v1 worklist parity: the written report, the verifier and amender rules, cancellation,
sample barcodes, result types, notifications, and the screens."""
from datetime import date
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse

import patients.services as ps
from billing import services as billing
from clocking.models import ShiftSession
from lab import services as lab
from lab.models import LabPanel, LabResult
from notifications.models import Notification
from rules import NotifKind, Role
from tests.helpers import settle, staff_member
from triage import services as t
from tests.helpers import second_verifier

VITALS = {"temperature_c": "36.8", "pulse_bpm": "80", "systolic_mmhg": "120", "diastolic_mmhg": "80",
          "respiratory_rate": "16", "spo2_percent": "98"}
REPORT = ("Haemoglobin is within the reference range on this sample. No further laboratory action is "
          "needed; clinical correlation is advised.")


class LabParityTests(TestCase):
    def setUp(self):
        self.enterContext(second_verifier())
        self.reception = staff_member("rec@hospital.local", Role.RECEPTION).user
        self.nurse = staff_member("nurse@hospital.local", Role.TRIAGE_NURSE).user
        self.doctor = staff_member("doc@hospital.local", Role.DOCTOR).user
        self.other_doctor = staff_member("doc2@hospital.local", Role.DOCTOR).user
        self.tech = staff_member("tech@hospital.local", Role.LAB_TECHNICIAN).user
        self.supervisor = staff_member("sup@hospital.local", Role.LAB_SUPERVISOR).user
        self.supervisor2 = staff_member("sup2@hospital.local", Role.LAB_SUPERVISOR).user
        self.admin = staff_member("adm@hospital.local", Role.ADMIN).user
        self.billing_officer = staff_member("bill@hospital.local", Role.BILLING).user
        for doc in (self.doctor, self.other_doctor):
            ShiftSession.objects.create(staff=doc.staff_profile, role=Role.DOCTOR, status="OPEN")
        self.patient = ps.create_patient(self.reception, first_name="Ann", last_name="Wanjiru", sex="F",
                                         date_of_birth=date(1990, 1, 1))
        self.enc = t.open_encounter(self.reception, self.patient, encounter_type="EMERGENCY", chief_complaint="Fall")
        t.record_triage(self.nurse, self.enc, dict(VITALS, priority="2", doctor=str(self.doctor.pk)))
        self.hb = self._test(code="HB", name="Haemoglobin", ref_low="12", ref_high="16",
                             critical_low="7", critical_high="20", price="300.00")

    def _test(self, **over):
        data = {"code": "HB", "name": "Test", "unit": "g/dL", "active": True}
        data.update(over)
        return lab.save_test(self.supervisor, data)

    def _order(self, test=None):
        return lab.order_test(self.doctor, self.enc, test or self.hb)

    def _collected(self, order):
        settle(self.billing_officer, self.enc)
        lab.collect(self.nurse, order)
        return order

    def _received(self, order, test_value="14"):
        self._collected(order)
        lab.receive(self.tech, order)
        return lab.enter_result(self.tech, order, test_value)

    def _released(self, order, value="14"):
        self._received(order, value)
        lab.submit_report(self.tech, order, REPORT)
        lab.verify(self.supervisor, order)
        return lab.release(self.supervisor, order)

    # Written report
    def test_report_is_needed_before_verification_and_must_be_long_enough(self):
        order = self._received(self._order())
        with self.assertRaises(ValidationError) as ctx:
            lab.submit_report(self.tech, order, "Too short.")
        self.assertIn("report", ctx.exception.message_dict)
        with self.assertRaises(ValidationError):
            lab.verify(self.supervisor, order)
        lab.submit_report(self.tech, order, REPORT)
        order.refresh_from_db()
        self.assertEqual(order.report_by, self.tech)
        self.assertIsNotNone(order.report_at)

    def test_report_cannot_be_written_before_the_result(self):
        order = self._collected(self._order())
        lab.receive(self.tech, order)
        with self.assertRaises(ValidationError):
            lab.submit_report(self.tech, order, REPORT)

    def test_the_person_who_wrote_the_report_cannot_verify_it(self):
        order = self._received(self._order())
        lab.submit_report(self.supervisor, order, REPORT)
        with self.assertRaises(ValidationError):
            lab.verify(self.supervisor, order)
        lab.verify(self.supervisor2, order)
        order.refresh_from_db()
        self.assertEqual(order.status, "VERIFIED")

    def test_verification_through_the_screen_is_refused_for_the_entrant(self):
        order = self._order()
        settle(self.billing_officer, self.enc)
        lab.collect(self.nurse, order)
        lab.receive(self.tech, order)
        lab.enter_result(self.supervisor, order, "14")
        lab.submit_report(self.tech, order, REPORT)
        self.client.force_login(self.supervisor)
        self.client.post(reverse("lab:action", args=[order.pk]), {"action": "verify"})
        order.refresh_from_db()
        self.assertEqual(order.status, "RESULTED")

    # Amendment
    def test_the_person_who_entered_the_latest_version_cannot_amend_it(self):
        order = self._released(self._order())
        lab.amend(self.supervisor2, order, "11", "Transcription error on the sheet")
        with self.assertRaises(ValidationError):
            lab.amend(self.supervisor2, order, "10", "Second correction by the same person")
        self.assertEqual(LabResult.objects.filter(order=order).count(), 2)

    def test_corrected_result_is_verified_again_by_someone_else_and_history_is_kept(self):
        order = self._released(self._order())
        lab.amend(self.supervisor2, order, "11", "Transcription error on the sheet")
        with self.assertRaises(ValidationError):
            lab.verify(self.supervisor2, order)
        lab.verify(self.supervisor, order)
        lab.release(self.supervisor, order)
        order.refresh_from_db()
        self.assertEqual(order.status, "RELEASED")
        versions = list(LabResult.objects.filter(order=order).order_by("version"))
        self.assertEqual([v.value_text for v in versions], ["14", "11"])
        self.assertEqual(versions[1].amend_reason, "Transcription error on the sheet")

    def test_correction_notifies_the_ordering_doctor(self):
        order = self._released(self._order())
        lab.amend(self.supervisor2, order, "11", "Transcription error on the sheet")
        self.assertTrue(Notification.objects.filter(recipient=self.doctor,
                                                    kind=NotifKind.RESULT_CORRECTED).exists())

    # Release notification and critical result
    def test_release_notifies_the_ordering_doctor(self):
        self._released(self._order())
        self.assertTrue(Notification.objects.filter(recipient=self.doctor,
                                                    kind=NotifKind.RESULT_RELEASED).exists())

    def test_critical_result_notifies_the_doctor_before_verification(self):
        order = self._order()
        self._received(order, "5")
        self.assertTrue(Notification.objects.filter(recipient=self.doctor,
                                                    kind=NotifKind.CRITICAL_RESULT).exists())
        order.refresh_from_db()
        self.assertEqual(order.status, "RESULTED")

    # Cancellation
    def test_cancel_is_refused_once_the_specimen_is_collected(self):
        order = self._collected(self._order())
        with self.assertRaises(ValidationError):
            lab.cancel(self.doctor, order, "Ordered in error")

    def test_cancel_needs_a_reason(self):
        order = self._order()
        with self.assertRaises(ValidationError) as ctx:
            lab.cancel(self.doctor, order, "  ")
        self.assertIn("reason", ctx.exception.message_dict)

    def test_paid_test_cannot_be_cancelled(self):
        order = self._order()
        settle(self.billing_officer, self.enc)
        with self.assertRaises(ValidationError):
            lab.cancel(self.doctor, order, "Changed my mind")

    def test_provisional_charge_must_be_voided_by_billing_before_cancel(self):
        order = self._order()
        with self.assertRaises(ValidationError):
            lab.cancel(self.doctor, order, "Ordered in error")
        billing.void_charge(self.billing_officer, order.charge, "Ordered in error")
        lab.cancel(self.doctor, order, "Ordered in error")
        order.refresh_from_db()
        self.assertEqual(order.status, "CANCELLED")
        self.assertEqual(order.cancel_reason, "Ordered in error")
        self.assertFalse(lab.outstanding(self.enc).exists())

    def test_other_doctor_cannot_cancel_someone_elses_test(self):
        order = self._order()
        with self.assertRaises(PermissionDenied):
            lab.cancel(self.other_doctor, order, "Not mine")

    def test_panel_charge_holder_waits_for_its_siblings(self):
        second = self._test(code="WBC", name="White cell count", price="30.00")
        panel = LabPanel.objects.create(code="FBC", name="Full blood count", price=Decimal("80"))
        panel.tests.add(self.hb, second)
        holder, sibling = lab.order_panel(self.doctor, self.enc, panel)
        if holder.charge_id is None:
            holder, sibling = sibling, holder
        with self.assertRaises(ValidationError):
            lab.cancel(self.doctor, holder, "Ordered in error")
        lab.cancel(self.tech, sibling, "Not needed")
        sibling.refresh_from_db()
        self.assertEqual(sibling.status, "CANCELLED")

    # Sample barcode
    def test_receive_records_an_optional_unique_sample_barcode(self):
        first = self._collected(self._order())
        lab.receive(self.tech, first, barcode=" ab-123 ")
        first.refresh_from_db()
        self.assertEqual(first.sample_barcode, "AB-123")
        second = self._collected(self._order())
        with self.assertRaises(ValidationError) as ctx:
            lab.receive(self.tech, second, barcode="ab-123")
        self.assertIn("barcode", ctx.exception.message_dict)

    def test_receive_without_barcode_is_allowed(self):
        order = self._collected(self._order())
        lab.receive(self.tech, order)
        order.refresh_from_db()
        self.assertEqual(order.status, "RECEIVED")
        self.assertEqual(order.sample_barcode, None)

    # Result types
    def test_numeric_result_must_be_a_number(self):
        order = self._collected(self._order())
        lab.receive(self.tech, order)
        with self.assertRaises(ValidationError) as ctx:
            lab.enter_result(self.tech, order, "abc")
        self.assertIn("value", ctx.exception.message_dict)

    def test_positive_negative_and_text_results_are_recorded_and_flagged(self):
        hiv = self._test(code="HIV", name="HIV screen", result_type="POSITIVE_NEGATIVE", price="20")
        urine = self._test(code="URN", name="Urine colour", result_type="TEXT", reference_text="Clear", price="20")
        plain = self._test(code="BLD", name="Blood group", result_type="TEXT", price="20")
        o_hiv, o_urine, o_plain = self._order(hiv), self._order(urine), self._order(plain)
        settle(self.billing_officer, self.enc)
        for order in (o_hiv, o_urine, o_plain):
            lab.collect(self.nurse, order)
            lab.receive(self.tech, order)
        with self.assertRaises(ValidationError):
            lab.enter_result(self.tech, o_hiv, "maybe")
        lab.enter_result(self.tech, o_hiv, "positive")
        lab.enter_result(self.tech, o_urine, "Cloudy")
        lab.enter_result(self.tech, o_plain, "O+")
        self.assertEqual(lab.current_result(o_hiv).flag, "POSITIVE")
        self.assertEqual(lab.current_result(o_hiv).value_text, "POSITIVE")
        self.assertEqual(lab.current_result(o_urine).flag, "ABNORMAL")
        self.assertEqual(lab.current_result(o_plain).flag, "NONE")

    def test_text_result_matching_the_reference_is_normal(self):
        urine = self._test(code="URN", name="Urine colour", result_type="TEXT", reference_text="Clear", price="20")
        order = self._collected(self._order(urine))
        lab.receive(self.tech, order)
        lab.enter_result(self.tech, order, "clear")
        self.assertEqual(lab.current_result(order).flag, "NORMAL")

    def test_catalogue_refuses_an_unknown_result_type(self):
        with self.assertRaises(ValidationError) as ctx:
            lab.save_test(self.supervisor, {"code": "NEW", "name": "New", "result_type": "BOGUS"})
        self.assertIn("result_type", ctx.exception.message_dict)

    def test_catalogue_saves_result_type_and_reference_text(self):
        test = lab.save_test(self.supervisor, {"code": "HIV", "name": "HIV", "result_type": "POSITIVE_NEGATIVE",
                                               "reference_text": "Negative"})
        test.refresh_from_db()
        self.assertEqual(test.result_type, "POSITIVE_NEGATIVE")
        self.assertEqual(test.reference_text, "Negative")

    # Screens
    def test_worklist_tabs_carry_counts_for_each_state(self):
        collected = self._collected(self._order())
        lab.receive(self.tech, collected)
        self.client.force_login(self.tech)
        response = self.client.get(reverse("lab:worklist"), {"tab": "to_enter"})
        self.assertEqual(response.status_code, 200)
        counts = {tab["key"]: tab["count"] for tab in response.context["tabs"]}
        self.assertEqual(counts["to_enter"], 1)
        self.assertEqual(counts["to_receive"], 0)
        self.assertEqual(len(response.context["rows"]), 1)
        self.assertEqual(response.context["rows"][0]["hospital_number"], self.patient.hospital_number)

    def test_worklist_row_shows_patient_test_and_ordering_details(self):
        order = self._order()
        self.client.force_login(self.tech)
        response = self.client.get(reverse("lab:worklist"), {"tab": "to_collect"})
        self.assertEqual(len(response.context["rows"]), 1)
        row = response.context["rows"][0]
        self.assertEqual(row["order"].pk, order.pk)
        self.assertEqual(row["reference"], "12 – 16 g/dL")
        self.assertEqual(row["ordered_by"], self.doctor.get_full_name())
        self.assertContains(response, self.patient.hospital_number)
        self.assertContains(response, "Haemoglobin")

    def test_order_detail_is_for_lab_staff_only(self):
        order = self._collected(self._order())
        lab.receive(self.tech, order)
        url = reverse("lab:order_detail", args=[order.pk])
        self.client.force_login(self.tech)
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Enter result")
        self.client.force_login(self.doctor)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.reception)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_printed_visit_results_show_history_report_and_release(self):
        order = self._released(self._order())
        lab.amend(self.supervisor2, order, "11", "Transcription error on the sheet")
        lab.verify(self.supervisor, order)
        lab.release(self.supervisor, order)
        self.client.force_login(self.doctor)
        response = self.client.get(reverse("lab:encounter_print", args=[self.enc.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Version 1: 14")
        self.assertContains(response, "Transcription error on the sheet")
        self.assertContains(response, "Haemoglobin is within the reference range")

    def test_order_detail_renders_in_every_state(self):
        order = self._order()
        url = reverse("lab:order_detail", args=[order.pk])
        self.client.force_login(self.supervisor)
        self.assertEqual(self.client.get(url).status_code, 200)
        self._collected(order)
        self.assertEqual(self.client.get(url).status_code, 200)
        lab.receive(self.tech, order)
        self.assertContains(self.client.get(url), "Enter result")
        lab.enter_result(self.tech, order, "14")
        self.assertContains(self.client.get(url), "Save report")
        lab.submit_report(self.tech, order, REPORT)
        page = self.client.get(url)
        self.assertContains(page, "Verify")
        lab.verify(self.supervisor, order)
        lab.release(self.supervisor, order)
        self.assertContains(self.client.get(url), "Correct this result")
        self.client.force_login(self.supervisor2)
        self.assertContains(self.client.get(url), "Correct this result")
        lab.amend(self.supervisor2, order, "11", "Transcription error on the sheet")
        self.client.force_login(self.supervisor2)
        self.assertNotContains(self.client.get(url), "Correct this result")
        lab.verify(self.supervisor, order)
        lab.release(self.supervisor, order)
        page = self.client.get(url)
        self.assertContains(page, "You entered the latest version of this result")
        self.assertNotContains(page, "Correct this result")
