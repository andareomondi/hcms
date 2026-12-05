"""Who sees which part of the patient record. Doctors and admins see everything; others see their own department."""
from datetime import date
from decimal import Decimal

from django.urls import reverse

from billing import services as billing
from billing.models import PriceItem
from doctors_portal.models import ClinicalNote
from patients import services as ps
from tests.test_clinical_modules import Base
from triage import services as triage

SECTIONS = {"vitals": "2. Chief Complaint", "notes": "3. Clinical History", "pharmacy": "5. Prescribed",
            "radiology": "4A. Diagnostic Imaging", "lab": "4B. Laboratory", "finance": "6. Charges and Payments",
            "account": "Account summary (all visits)"}


class RecordVisibilityTests(Base):
    def setUp(self):
        super().setUp()
        self.patient = ps.create_patient(self.reception, first_name="Grace", last_name="Akinyi", sex="F",
                                         date_of_birth=date(1995, 3, 3))
        enc = triage.open_encounter(self.reception, self.patient, encounter_type="ROUTINE", chief_complaint="Cough")
        ClinicalNote.objects.create(encounter=enc, author=self.doctor, presenting_complaint="Cough",
                                    examination="Chest crackles", diagnosis="Pneumonia", plan="Amoxicillin")
        price = PriceItem.objects.create(code="VIS_CONS", name="Consultation", amount=Decimal("800.00"))
        billing.create_service_charge(self.billing_officer, enc, price_item=price, description="Consultation")

    def _shown(self, user, url_name="patients:file"):
        self.client.force_login(user)
        response = self.client.get(reverse(url_name, args=[self.patient.pk]))
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        return {key: label in body for key, label in SECTIONS.items()}

    def test_doctor_sees_every_section(self):
        self.assertTrue(all(self._shown(self.doctor).values()))

    def test_admin_sees_every_section(self):
        self.assertTrue(all(self._shown(self.admin).values()))

    def test_nurse_sees_vitals_but_not_physician_notes_or_money(self):
        shown = self._shown(self.nurse)
        self.assertTrue(shown["vitals"])
        self.assertFalse(shown["notes"])
        self.assertFalse(shown["finance"])
        self.assertFalse(shown["account"])

    def test_billing_sees_money_only(self):
        shown = self._shown(self.billing_officer)
        self.assertTrue(shown["finance"])
        self.assertTrue(shown["account"])
        self.assertFalse(shown["notes"])
        self.assertFalse(shown["vitals"])

    def test_print_copy_follows_the_same_rules_as_the_file(self):
        for user in (self.doctor, self.admin):
            self.assertEqual(self._shown(user, "patients:print_file"), self._shown(user, "patients:file"))

    def test_only_doctor_reception_and_admin_may_print_the_record(self):
        from tests.helpers import staff_member
        from rules import Role
        reception = staff_member("desk@hospital.local", Role.RECEPTION)
        self.client.force_login(reception.user)
        self.assertEqual(self.client.get(reverse("patients:print_file", args=[self.patient.pk])).status_code, 200)
        for user in (self.nurse, self.billing_officer, self.pharmacist):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse("patients:print_file", args=[self.patient.pk])).status_code, 403)

    def test_reception_sees_the_whole_record(self):
        from tests.helpers import staff_member
        from rules import Role
        reception = staff_member("desk2@hospital.local", Role.RECEPTION)
        self.assertTrue(all(self._shown(reception.user).values()))

    def test_lab_technician_and_supervisor_see_what_the_doctor_sees(self):
        from tests.helpers import staff_member
        from rules import Role
        for role in (Role.LAB_TECHNICIAN, Role.LAB_SUPERVISOR):
            staff = staff_member(f"{role.lower()}@hospital.local", role)
            self.assertTrue(all(self._shown(staff.user).values()), role)

    def test_viewing_and_printing_are_logged(self):
        from core.models import AuditEvent
        self._shown(self.doctor)
        self._shown(self.doctor, "patients:print_file")
        self.assertTrue(AuditEvent.objects.filter(action="patient.file_viewed",
                                                  actor_user_id=self.doctor.pk).exists())
        self.assertTrue(AuditEvent.objects.filter(action="patient.record_printed",
                                                  actor_user_id=self.doctor.pk).exists())

    def test_a_denied_print_is_not_logged_as_printed(self):
        from core.models import AuditEvent
        self.client.force_login(self.nurse)
        self.client.get(reverse("patients:print_file", args=[self.patient.pk]))
        self.assertFalse(AuditEvent.objects.filter(action="patient.record_printed",
                                                   actor_user_id=self.nurse.pk).exists())
