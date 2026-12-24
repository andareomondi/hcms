"""Vitals at birth for each newborn (range-checked, corrections audited, kept in history) and the
after-birth report PDF. Roles without the maternity record capability get 403."""
from datetime import date, timedelta

from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

import patients.services as ps
from core.models import AuditEvent
from access.audit_actions import AuditAction
from maternity import services as mat
from maternity.models import Newborn
from maternity.report import build_after_birth_report
from tests.helpers import priced_delivery
from tests.test_clinical_modules import Base


class VitalsSetup(Base):
    def setUp(self):
        super().setUp()
        self.mother = ps.create_patient(self.reception, first_name="Grace", last_name="Akinyi", sex="F",
                                        date_of_birth=date(1995, 3, 3))
        self.preg = mat.open_pregnancy(self.nurse, self.mother, {
            "gravida": "2", "parity": "1", "lmp": "2026-01-01", "edd": "2026-10-08", "risk_factors": ""})
        visit = priced_delivery(self.admin, self.reception, self.mother)
        when = (timezone.now() - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")
        self.delivery = mat.record_delivery(self.nurse, self.preg, {
            "delivered_at": when, "delivery_type": "VAGINAL", "outcome": "LIVE_BIRTH",
            "attendant": "Midwife A", "encounter": str(visit.pk)})
        self.newborn = mat.add_newborn(self.nurse, self.delivery, {
            "temporary_name": "Baby A", "sex": "F", "birth_order": "1", "birth_weight_kg": "3.10",
            "apgar_1": "8", "apgar_5": "9"})
        self.vitals = {"heart_rate_bpm": "140", "respiratory_rate": "48", "temperature_c": "36.8",
                       "spo2_percent": "98", "bp_systolic": "70", "bp_diastolic": "40",
                       "birth_length_cm": "50.5", "head_circumference_cm": "34.0"}

    def _audit(self, action):
        return AuditEvent.objects.filter(action=action)

class NewbornVitalsTests(VitalsSetup):
    def test_vitals_save_and_audit(self):
        mat.record_newborn_vitals(self.nurse, self.newborn, self.vitals)
        self.newborn.refresh_from_db()
        self.assertEqual(self.newborn.heart_rate_bpm, 140)
        self.assertEqual(str(self.newborn.temperature_c), "36.8")
        self.assertEqual(str(self.newborn.birth_length_cm), "50.5")
        self.assertEqual(self._audit(AuditAction.NEWBORN_VITALS_RECORDED).count(), 1)

    def test_out_of_range_vitals_are_refused_and_nothing_is_saved(self):
        with self.assertRaises(ValidationError) as ctx:
            mat.record_newborn_vitals(self.nurse, self.newborn, dict(self.vitals, heart_rate_bpm="300",
                                                                     spo2_percent="101"))
        self.assertIn("heart_rate_bpm", ctx.exception.message_dict)
        self.assertIn("spo2_percent", ctx.exception.message_dict)
        self.newborn.refresh_from_db()
        self.assertIsNone(self.newborn.heart_rate_bpm)

    def test_non_numeric_and_half_blood_pressure_are_refused(self):
        with self.assertRaises(ValidationError) as ctx:
            mat.record_newborn_vitals(self.nurse, self.newborn, dict(self.vitals, temperature_c="warm"))
        self.assertIn("temperature_c", ctx.exception.message_dict)
        with self.assertRaises(ValidationError) as ctx:
            mat.record_newborn_vitals(self.nurse, self.newborn, dict(self.vitals, bp_diastolic=""))
        self.assertIn("bp_diastolic", ctx.exception.message_dict)

    def test_changing_a_recorded_value_needs_a_reason_and_keeps_history(self):
        mat.record_newborn_vitals(self.nurse, self.newborn, self.vitals)
        with self.assertRaises(ValidationError) as ctx:
            mat.record_newborn_vitals(self.nurse, self.newborn, dict(self.vitals, heart_rate_bpm="150"))
        self.assertIn("reason", ctx.exception.message_dict)
        mat.record_newborn_vitals(self.nurse, self.newborn,
                                  dict(self.vitals, heart_rate_bpm="150", reason="Re-counted after cry"))
        self.newborn.refresh_from_db()
        self.assertEqual(self.newborn.heart_rate_bpm, 150)
        self.assertEqual(Newborn.history.filter(id=self.newborn.pk).count(), 3)  # create, first save, correction
        audit = self._audit(AuditAction.NEWBORN_VITALS_RECORDED).order_by("created_at").last()
        self.assertEqual(audit.detail["reason"], "Re-counted after cry")

    def test_vitals_can_be_given_when_the_newborn_is_added(self):
        second = mat.add_newborn(self.nurse, self.delivery, dict(self.vitals, temporary_name="Baby B",
                                                                 sex="M", birth_order="2"))
        self.assertEqual(second.respiratory_rate, 48)


class AfterBirthReportTests(VitalsSetup):
    def test_report_is_a_pdf_with_the_vitals(self):
        mat.record_newborn_vitals(self.nurse, self.newborn, self.vitals)
        pdf = build_after_birth_report(self.preg)
        self.assertTrue(pdf.startswith(b"%PDF"))

    def test_download_returns_pdf_and_is_audited(self):
        mat.record_newborn_vitals(self.nurse, self.newborn, self.vitals)
        self.client.force_login(self.nurse)
        url = reverse("maternity:after_birth_report", args=[self.preg.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF"))
        self.assertEqual(self._audit(AuditAction.AFTER_BIRTH_REPORT_DOWNLOADED).count(), 1)

    def test_role_without_capability_gets_403_for_report_and_vitals(self):
        self.client.force_login(self.reception)
        url = reverse("maternity:after_birth_report", args=[self.preg.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        vit_url = reverse("maternity:record_newborn_vitals", args=[self.newborn.pk])
        self.assertEqual(self.client.post(vit_url, self.vitals).status_code, 403)
        self.newborn.refresh_from_db()
        self.assertIsNone(self.newborn.heart_rate_bpm)
        self.assertEqual(self._audit(AuditAction.AFTER_BIRTH_REPORT_DOWNLOADED).count(), 0)

    def test_detail_page_has_labelled_vitals_inputs_and_report_link(self):
        self.client.force_login(self.nurse)
        response = self.client.get(reverse("maternity:detail", args=[self.preg.pk]))
        self.assertContains(response, "Vitals at birth")
        self.assertContains(response, "Heart rate")
        self.assertContains(response, reverse("maternity:record_newborn_vitals", args=[self.newborn.pk]))
        self.assertContains(response, reverse("maternity:after_birth_report", args=[self.preg.pk]))
