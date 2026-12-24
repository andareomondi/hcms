"""Surgical case screen: header, readiness panel, section nav and sign-off status. Presentation only, so these
tests read the rendered page and the context the view supplies; the gates are tested in test_surgery_step4."""
from datetime import timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from surgery import services as s
from surgery.models import SurgicalCase

from .test_clinical_modules import Base


class SurgicalCaseUITests(Base):
    def setUp(self):
        super().setUp()
        self.theatre = s.save_theatre(self.admin, {"name": "Theatre 9", "active": True})
        self.procedure = s.save_procedure(self.admin, {"code": "HERN", "name": "Hernia repair",
                                                       "price": "30000.00", "active": True})
        start = timezone.localtime(timezone.now() + timedelta(days=2)).replace(tzinfo=None, second=0, microsecond=0)
        self.case = s.book(self.doctor, self.enc, {
            "procedure": str(self.procedure.pk), "theatre": str(self.theatre.pk),
            "scheduled_start": start.isoformat(timespec="minutes"), "expected_minutes": "60",
            "priority": "ROUTINE", "indication": "Inguinal hernia"})

    def test_surgeon_sees_procedure_theatre_and_readiness_items(self):
        self.client.force_login(self.doctor)
        response = self.client.get(reverse("surgery:case", args=[self.case.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Hernia repair")
        self.assertContains(response, "Theatre 9")
        self.assertContains(response, "Status: Booked")
        self.assertContains(response, "Readiness to start")
        self.assertContains(response, "8 outstanding before this case can start")
        for _field, label in SurgicalCase.CHECKLIST:
            self.assertContains(response, label)
        self.assertContains(response, "Signed consent form on file")
        self.assertContains(response, "Anaesthetist named on the team")
        # Sign-off shows both signatories as outstanding.
        self.assertContains(response, "Surgeon")
        self.assertContains(response, "Anaesthetist")
        self.assertContains(response, "0 of 2 signed")
        self.assertEqual(response.context["readiness"]["consent_on_file"], False)
        self.assertEqual(len(response.context["readiness"]["checklist"]), len(SurgicalCase.CHECKLIST))

    def test_form_actions_are_unchanged(self):
        self.client.force_login(self.doctor)
        response = self.client.get(reverse("surgery:case", args=[self.case.pk]))
        content = response.content.decode()
        self.assertIn(reverse("surgery:checklist", args=[self.case.pk]), content)
        self.assertIn(reverse("surgery:record", args=[self.case.pk, "consent"]), content)
        self.assertIn(reverse("surgery:record", args=[self.case.pk, "team"]), content)
        self.assertIn(reverse("surgery:stop", args=[self.case.pk]), content)
        self.assertContains(response, "Save checklist")

    def test_role_without_surgery_access_gets_403(self):
        self.client.force_login(self.billing_officer)
        self.assertEqual(self.client.get(reverse("surgery:case", args=[self.case.pk])).status_code, 403)
