"""Patient file: legacy layout, longitudinal visits, allergy banner and account totals."""
from decimal import Decimal

from django.urls import reverse

from billing import services as billing
from billing.models import PriceItem
from doctors_portal.models import ClinicalNote
from patients import services as ps
from tests.test_clinical_modules import Base


class PatientFileTests(Base):
    def setUp(self):
        super().setUp()
        ps.record_allergy(self.nurse, self.patient, substance="Penicillin", category="DRUG", severity="SEVERE",
                          reaction="Rash")
        ClinicalNote.objects.create(encounter=self.enc, author=self.doctor, presenting_complaint="Cough",
                                    examination="Chest crackles", diagnosis="Pneumonia", plan="Amoxicillin")
        price = PriceItem.objects.create(code="FILE_CONS", name="Consultation", amount=Decimal("800.00"))
        billing.create_service_charge(self.billing_officer, self.enc, price_item=price, description="Consultation")

    def test_file_shows_header_allergies_visits_and_notes_in_legacy_order(self):
        self.client.force_login(self.doctor)
        response = self.client.get(reverse("patients:file", args=[self.patient.pk]))
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        # Legacy order: letterhead, past medical history and allergies, then each visit: 2, 3 (clinical sections).
        for heading in ["Hospital Clinical Record", "Past Medical History", "Visit 1", "2. Chief Complaint",
                        "3. Clinical History (HPI), ROS", "Working Diagnosis / Clinical Impression",
                        "Management &amp; Treatment Plan"]:
            self.assertIn(heading, body)
        self.assertLess(body.index("Past Medical History"), body.index("Visit 1"))
        self.assertLess(body.index("2. Chief Complaint"), body.index("3. Clinical History"))
        self.assertContains(response, "Penicillin")
        self.assertContains(response, "Chest crackles")
        # Clinical staff do not hold finance capabilities, so the account summary and charges stay hidden.
        self.assertNotContains(response, "Account summary (all visits)")
        self.assertNotContains(response, "6. Charges and Payments")

    def test_account_summary_and_charges_are_shown_to_billing_staff(self):
        self.client.force_login(self.billing_officer)
        response = self.client.get(reverse("patients:file", args=[self.patient.pk]))
        self.assertContains(response, "Account summary (all visits)")
        self.assertContains(response, "6. Charges and Payments")

    def test_outstanding_balance_is_shown_only_once_it_is_approved(self):
        self.client.force_login(self.billing_officer)
        billing.approve_charges(self.billing_officer, self.enc)
        response = self.client.get(reverse("patients:file", args=[self.patient.pk]))
        self.assertContains(response, "Outstanding Balance")
        owed = billing.balance(self.enc)
        self.assertGreater(owed, Decimal("0"))
        self.assertContains(response, f"{owed:.2f}")

    def test_active_allergy_appears_in_the_banner(self):
        self.client.force_login(self.doctor)
        self.assertContains(self.client.get(reverse("patients:file", args=[self.patient.pk])), "Penicillin")

    def test_detail_page_links_to_the_file(self):
        self.client.force_login(self.doctor)
        response = self.client.get(reverse("patients:detail", args=[self.patient.pk]))
        self.assertContains(response, reverse("patients:file", args=[self.patient.pk]))


class DomainNavigationTests(Base):
    def test_sidebar_uses_hospital_domains_not_app_names(self):
        from hospital_system.navigation import GROUPS
        labels = [g["label"] for g in GROUPS]
        for expected in ["Patients & front desk", "Clinical", "Surgery", "Pharmacy", "Maternity & children",
                         "Wards & beds", "Finance", "My work", "Administration"]:
            self.assertIn(expected, labels)
        for app_name in ["Doctors portal", "Triage & queue", "Claims", "Theatre", "Laboratory", "Radiology"]:
            self.assertNotIn(app_name, labels)

    def test_every_sidebar_link_resolves_to_a_real_route(self):
        from django.urls import reverse
        from hospital_system.navigation import GROUPS
        for group in GROUPS:
            for item in group["items"]:
                reverse(item["url"], kwargs=item.get("kwargs"))
