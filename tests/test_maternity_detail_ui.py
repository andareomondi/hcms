"""The maternity detail screen shows the key pregnancy facts, the newborns and their vaccinations,
and keeps every form the server accepts. A role without the record capability gets 403."""
from datetime import date, timedelta

from django.urls import reverse
from django.utils import timezone

import patients.services as ps
from maternity import services as mat
from rules import Role
from tests.helpers import priced_delivery, staff_member
from tests.test_clinical_modules import Base


class MaternityDetailUITests(Base):
    def setUp(self):
        super().setUp()
        self.mother = ps.create_patient(self.reception, first_name="Grace", last_name="Akinyi", sex="F",
                                        date_of_birth=date(1995, 3, 3))
        self.form = {"gravida": "2", "parity": "1", "lmp": "2026-01-01", "edd": "2026-10-08",
                     "risk_factors": "Hypertension in previous pregnancy"}
        self.preg = mat.open_pregnancy(self.nurse, self.mother, self.form)
        mat.record_anc(self.nurse, self.preg, {"visit_date": "2026-03-01", "gestation_weeks": "12",
                                               "weight_kg": "61.5", "systolic_mmhg": "118",
                                               "diastolic_mmhg": "76", "notes": "Well"})
        self.url = reverse("maternity:detail", args=[self.preg.pk])

    def _delivered(self):
        visit = priced_delivery(self.admin, self.reception, self.mother)
        when = (timezone.now() - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")
        delivery = mat.record_delivery(self.nurse, self.preg, {"delivered_at": when, "delivery_type": "VAGINAL",
                                                               "outcome": "LIVE_BIRTH", "attendant": "Midwife A",
                                                               "encounter": str(visit.pk)})
        mat.add_newborn(self.nurse, delivery, {"temporary_name": "Baby A", "sex": "F", "birth_order": "1",
                                               "birth_weight_kg": "3.10", "apgar_1": "8", "apgar_5": "9"})
        return delivery

    def test_clinician_sees_pregnancy_key_facts(self):
        self.client.force_login(self.nurse)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        for text in ("Grace Akinyi", "G2 P1", "Last menstrual period", "Due date", "08 Oct 2026",
                     "Gestation at last visit", "12 weeks", "Antenatal visits", "Hypertension in previous pregnancy",
                     "118/76", "Well", "Labour board"):
            self.assertContains(response, text)
        self.assertContains(response, reverse("maternity:add_anc", args=[self.preg.pk]))

    def test_clinician_sees_newborn_list_and_vaccinations(self):
        delivery = self._delivered()
        self.client.force_login(self.nurse)
        response = self.client.get(self.url)
        self.assertContains(response, "Newborns")
        self.assertContains(response, "Newborn 1: Baby A")
        self.assertContains(response, "Apgar 8/9")
        self.assertContains(response, "Name corrections")
        self.assertContains(response, reverse("maternity:add_newborn", args=[self.preg.pk]))
        self.assertContains(response, reverse("maternity:request_correction",
                                              args=[delivery.newborns.first().pk]))
        self.assertContains(response, "Vaccinations")
        self.assertContains(response, "No stock in pharmacy")
        self.assertEqual(response.context["vaccine_total"], delivery.newborns.first().vaccinations.count())

    def test_role_without_record_capability_gets_403(self):
        self.client.force_login(self.reception)
        self.assertEqual(self.client.get(self.url).status_code, 403)
