"""Revamp phase 2 to 5: patient file addenda, departmental dashboards, unpriced items, navigation."""
from django.urls import reverse

from dashboards.departments import DEPARTMENTS
from doctors_portal.models import ClinicalNote, ClinicalNoteAddendum
from hospital_system.navigation import build_nav
from pharmacy import services as ph
from patients import services as ps
from rules import Cap
from tests.test_clinical_modules import Base


class PatientFileAddendumTests(Base):
    def test_addenda_are_shown_under_the_note_they_correct(self):
        note = ClinicalNote.objects.create(encounter=self.enc, author=self.doctor, presenting_complaint="Cough",
                                           diagnosis="Bronchitis")
        ClinicalNoteAddendum.objects.create(note=note, author=self.doctor, text="Correction: diagnosis is pneumonia")
        self.client.force_login(self.doctor)
        body = self.client.get(reverse("patients:file", args=[self.patient.pk])).content.decode()
        self.assertIn("Correction: diagnosis is pneumonia", body)
        self.assertIn("Addendum", body)


class DepartmentDashboardTests(Base):
    def test_every_department_page_renders_for_an_admin(self):
        self.client.force_login(self.admin)
        for slug in DEPARTMENTS:
            response = self.client.get(reverse("dashboards:department", args=[slug]))
            self.assertEqual(response.status_code, 200, slug)

    def test_department_page_needs_a_capability_in_the_view(self):
        # The billing officer's dashboard is allowed; the nurse has no billing capability, so the view refuses.
        self.client.force_login(self.nurse)
        self.assertEqual(self.client.get(reverse("dashboards:department", args=["billing"])).status_code, 403)
        self.client.force_login(self.billing_officer)
        self.assertEqual(self.client.get(reverse("dashboards:department", args=["billing"])).status_code, 200)

    def test_unknown_department_is_not_found(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("dashboards:department", args=["nope"])).status_code, 404)

    def test_department_layouts_only_use_known_charts(self):
        from dashboards.charts import BUILDERS
        for slug, spec in DEPARTMENTS.items():
            for _, ids in spec["layout"]:
                for cid in ids:
                    self.assertIn(cid, BUILDERS, f"{slug}: {cid}")


class NavigationTests(Base):
    def _labels(self, user):
        from staff.permissions import capabilities_for_user
        request = type("R", (), {"path": "/"})()
        return {item["label"] for group in build_nav(request, capabilities_for_user(user)) for item in group["items"]}

    def test_department_links_follow_capabilities(self):
        self.assertIn("Billing", self._labels(self.admin))
        self.assertNotIn("Billing", self._labels(self.nurse))
        self.assertIn("Items without a price", self._labels(self.admin))


class UnpricedItemTests(Base):
    def setUp(self):
        super().setUp()
        self.unpriced = self.medicine("NOPRICE", price_item="")
        self.priced = self.medicine("PRICED", price="25.00")

    def test_unpriced_page_lists_only_items_without_a_price(self):
        self.client.force_login(self.admin)
        body = self.client.get(reverse("billing:unpriced")).content.decode()
        self.assertIn(f"?edit={self.unpriced.pk}", body)
        self.assertNotIn(f"?edit={self.priced.pk}", body)

    def test_unpriced_page_refuses_people_who_cannot_set_prices(self):
        self.client.force_login(self.nurse)
        self.assertEqual(self.client.get(reverse("billing:unpriced")).status_code, 403)

    def test_dispense_refusal_links_to_the_price_for_catalogue_holders(self):
        rx = self.rx(self.unpriced, 2)
        ph.confirm_check(self.pharmacist, rx)
        ph.confirm_check(self.pharmacist, rx)
        self.client.force_login(self.pharmacist)
        response = self.client.post(reverse("pharmacy:dispense", args=[rx.pk]), {"quantity": "1"}, follow=True)
        self.assertContains(response, "has no price, so it cannot be dispensed")
        # Pharmacists hold the medicine-catalogue capability, so the page offers the link straight away.
        self.assertContains(response, f"?edit={self.unpriced.pk}")
        self.assertContains(response, "Link a price now")

    def test_refusal_creates_no_charge_and_no_dispense(self):
        from pharmacy.models import Dispense
        rx = self.rx(self.unpriced, 2)
        ph.confirm_check(self.pharmacist, rx)
        ph.confirm_check(self.pharmacist, rx)
        before = Dispense.objects.count()
        with self.assertRaises(Exception):
            ph.dispense(self.pharmacist, rx, 1)
        self.assertEqual(Dispense.objects.count(), before)


class TemporaryChildrenTests(Base):
    def setUp(self):
        super().setUp()
        from datetime import date, timedelta

        from django.utils import timezone

        from maternity import services as mat
        from patients import services as ps
        from tests.helpers import priced_delivery
        self.mat = mat
        self.mother = ps.create_patient(self.reception, first_name="Grace", last_name="Akinyi", sex="F",
                                        date_of_birth=date(1995, 3, 3))
        form = {"gravida": "2", "parity": "1", "lmp": "2026-01-01", "edd": "2026-10-08", "risk_factors": ""}
        preg = mat.open_pregnancy(self.nurse, self.mother, form)
        visit = priced_delivery(self.admin, self.reception, self.mother)
        when = (timezone.now() - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")
        delivery = mat.record_delivery(self.nurse, preg, {"delivered_at": when, "delivery_type": "VAGINAL",
                                                          "outcome": "LIVE_BIRTH", "attendant": "Midwife A",
                                                          "encounter": str(visit.pk)})
        self.baby = mat.add_newborn(self.nurse, delivery, {"temporary_name": "Baby Akinyi", "sex": "F",
                                                           "birth_order": "1"})

    def test_newborn_is_listed_until_a_correction_is_applied(self):
        from maternity.models import NameCorrection
        self.client.force_login(self.nurse)
        self.assertContains(self.client.get(reverse("maternity:temporary_children")), "Baby Akinyi")
        NameCorrection.objects.create(newborn=self.baby, first_name="Amina", last_name="Akinyi", reason="Named",
                                      status="APPLIED", requested_by=self.nurse)
        self.assertNotContains(self.client.get(reverse("maternity:temporary_children")), "Baby Akinyi")

    def test_pending_correction_is_counted_but_the_name_stays_listed(self):
        from maternity.models import NameCorrection
        NameCorrection.objects.create(newborn=self.baby, first_name="Amina", last_name="Akinyi", reason="Named",
                                      status="PENDING", requested_by=self.nurse)
        self.client.force_login(self.nurse)
        body = self.client.get(reverse("maternity:temporary_children")).content.decode()
        self.assertIn("Baby Akinyi", body)
        self.assertIn("1 correction(s) waiting", body)

    def test_people_without_maternity_access_cannot_open_it(self):
        self.client.force_login(self.reception)
        self.assertEqual(self.client.get(reverse("maternity:temporary_children")).status_code, 403)
