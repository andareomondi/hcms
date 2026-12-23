"""v1 parity for three screens: approvals and reviews, the dispensing worklist, and ward setup.

Each test renders the page for a role that should see it, checks the information v1 showed is present,
and checks that a role without the capability gets 403. Fixtures go through the real services where a
service exists."""
from datetime import date

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

import patients.services as ps
from patients.models import PatientChangeRequest, PossibleDuplicate
from pharmacy import services as ph
from rules import Role
from tests.helpers import LONG_ADMISSION_REASON, staff_member
from tests.test_clinical_modules import Base, FUTURE
from wards import services as w


class DispensingWorklistParityTests(Base):
    def setUp(self):
        super().setUp()
        self.med = self.medicine("PARA")
        self.stock(self.med, "B1", FUTURE, 20)

    def test_worklist_shows_prescriber_allergy_and_dispense_history(self):
        ps.record_allergy(self.triage_nurse, self.patient, substance="Paracetamol", category="DRUG", severity="SEVERE")
        rx = ph.prescribe(self.doctor, self.enc, self.med, {
            "dose": "1 tab", "frequency": "TDS", "duration_days": "3", "quantity": "10",
            "allergy_override_reason": "Only option, observed"})
        self.dispense_checked(rx, 4)
        self.client.force_login(self.pharmacist)
        response = self.client.get(reverse("pharmacy:worklist"))
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertContains(response, "Allergy: Paracetamol")
        self.assertContains(response, "Prescriber's override: Only option, observed")
        self.assertContains(response, "Prescribed by")
        self.assertContains(response, self.doctor.get_full_name() or self.doctor.email)
        self.assertContains(response, "given 4 · remaining 6")
        self.assertContains(response, "1 dispense(s) so far. Last: 4")
        self.assertIn("Ready to dispense", body)
        self.assertIn("Needs a second check", body)
        self.assertIn("Out of stock", body)

    def test_worklist_without_allergy_has_no_allergy_warning(self):
        self.rx(self.med, 5)
        self.client.force_login(self.pharmacist)
        response = self.client.get(reverse("pharmacy:worklist"))
        self.assertNotContains(response, "Allergy:")
        self.assertContains(response, "Nothing dispensed yet.")

    def test_worklist_forbidden_for_doctor(self):
        self.client.force_login(self.doctor)
        self.assertEqual(self.client.get(reverse("pharmacy:worklist")).status_code, 403)


class ApprovalsParityTests(TestCase):
    def setUp(self):
        self.reception = staff_member("rec-appr@hospital.local", Role.RECEPTION).user
        self.admin = staff_member("adm-appr@hospital.local", Role.ADMIN).user
        self.doctor = staff_member("doc-appr@hospital.local", Role.DOCTOR).user
        self.patient = ps.create_patient(self.reception, first_name="Grace", last_name="Akinyi", sex="F",
                                         date_of_birth=date(1960, 3, 4))
        self.url = reverse("patients:approvals")

    def test_pending_death_shows_requester_and_time(self):
        ps.request_death(self.doctor, self.patient, deceased_on=timezone.localdate(), place="Ward 2", cause="")
        self.client.force_login(self.admin)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.patient.hospital_number)
        self.assertContains(response, "Requested by")
        self.assertContains(response, "Ward 2")

    def test_duplicate_shows_raiser_matched_fields_and_candidate_number(self):
        candidate = ps.create_patient(self.reception, first_name="Grace", last_name="Akinyi", sex="F",
                                      date_of_birth=date(1975, 8, 9))
        PossibleDuplicate.objects.create(patient=self.patient, candidate_ids=[str(candidate.pk)],
                                         matched_fields=["name", "date of birth"], reason="Walk-in with same name",
                                         raised_by=self.reception)
        self.client.force_login(self.admin)
        response = self.client.get(self.url)
        self.assertContains(response, "Raised by")
        self.assertContains(response, "Matched on name, date of birth")
        self.assertContains(response, "Possible match: " + candidate.hospital_number)
        self.assertContains(response, "Walk-in with same name")

    def test_history_tab_shows_decided_death_and_reviewed_duplicate(self):
        ps.request_death(self.doctor, self.patient, deceased_on=timezone.localdate(), place="Ward 2", cause="")
        change = PatientChangeRequest.objects.get(patient=self.patient, change_type="DEATH")
        ps.decide_death(self.admin, change, approve=False, reason="Date is wrong")
        PossibleDuplicate.objects.create(patient=self.patient, candidate_ids=[], matched_fields=["name"],
                                         reason="Same name", raised_by=self.reception, status="RESOLVED",
                                         reviewed_by=self.admin, reviewed_at=timezone.now(), review_note="Different people")
        self.client.force_login(self.admin)
        response = self.client.get(self.url)
        self.assertContains(response, 'id="tab-history"')
        self.assertContains(response, "Death records decided")
        self.assertContains(response, "Not accepted")
        self.assertContains(response, "Date is wrong")
        self.assertContains(response, "Possible duplicates reviewed")
        self.assertContains(response, "Different people")
        self.assertContains(response, "Decided by")

    def test_reception_gets_403(self):
        self.client.force_login(self.reception)
        self.assertEqual(self.client.get(self.url).status_code, 403)


class WardSetupParityTests(Base):
    def setUp(self):
        super().setUp()
        self.ward = w.save_ward(self.admin, {"code": "MED", "name": "Medical ward",
                                             "observation_interval_hours": "4"})
        self.bed1 = w.add_bed(self.admin, self.ward, {"label": "1"})
        self.bed2 = w.add_bed(self.admin, self.ward, {"label": "2"})
        self.bed_type = w.save_bed_type(self.admin, {"name": "General", "price": "1500.00"})
        w.set_bed_type(self.admin, self.bed1, self.bed_type)
        self.consulting()
        w.admit(self.doctor, self.enc, self.bed1, {"admission_type": "EMERGENCY", "reason": LONG_ADMISSION_REASON,
                                                   "diagnosis": "Pneumonia", "expected_discharge": ""})

    def test_setup_shows_capacity_occupancy_status_and_observations_to_admin(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("wards:setup"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "2 bed(s)")
        self.assertContains(response, "1 (50%)")
        self.assertContains(response, "Every 4 h")
        self.assertContains(response, "Occupied")
        self.assertContains(response, "Vacant")
        self.assertContains(response, "Being cleaned / out of service")
        self.assertContains(response, "Occupied by")
        self.assertContains(response, "Ann Wanjiru")

    def test_setup_forbidden_for_nurse(self):
        self.client.force_login(self.nurse)
        self.assertEqual(self.client.get(reverse("wards:setup")).status_code, 403)
