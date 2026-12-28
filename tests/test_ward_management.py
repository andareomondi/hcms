"""Ward and bed management: rename, activate and deactivate wards, edit beds, take beds out of service."""
from django.core.exceptions import ValidationError
from django.test import Client
from django.urls import reverse

from wards import services as w
from wards.models import Bed, Ward
from tests.test_ward_stay import WardStayTests, LONG_REASON


class WardManagementTests(WardStayTests):
    def test_rename_a_ward_and_keep_its_code_unique(self):
        ward = w.save_ward(self.admin, {"code": "SURG", "name": "Surgical"})
        w.save_ward(self.admin, {"code": "SURG", "name": "Surgical Ward A", "active": True}, ward=ward)
        ward.refresh_from_db()
        self.assertEqual(ward.name, "Surgical Ward A")
        other = w.save_ward(self.admin, {"code": "PAED", "name": "Paediatrics"})
        with self.assertRaises(ValidationError):
            w.save_ward(self.admin, {"code": "SURG", "name": "x"}, ward=other)

    def test_a_ward_can_be_activated_and_deactivated_when_empty(self):
        self.assertTrue(self.ward.active)
        w.set_ward_active(self.admin, self.ward, False)
        self.ward.refresh_from_db()
        self.assertFalse(self.ward.active)
        w.set_ward_active(self.admin, self.ward, True)
        self.ward.refresh_from_db()
        self.assertTrue(self.ward.active)

    def test_a_ward_with_patients_cannot_be_deactivated(self):
        self.admit()
        with self.assertRaises(ValidationError):
            w.set_ward_active(self.admin, self.ward, False)
        with self.assertRaises(ValidationError):
            w.save_ward(self.admin, {"code": "MED", "name": "Medical", "active": False}, ward=self.ward)
        self.ward.refresh_from_db()
        self.assertTrue(self.ward.active)

    def test_bed_can_be_renamed_and_marked_isolation(self):
        w.update_bed(self.admin, self.bed, {"label": "1A", "isolation": True})
        self.bed.refresh_from_db()
        self.assertEqual(self.bed.label, "1A")
        self.assertTrue(self.bed.isolation)

    def test_bed_label_must_be_unique_on_its_ward(self):
        w.add_bed(self.admin, self.ward, {"label": "2"})
        with self.assertRaises(ValidationError):
            w.update_bed(self.admin, self.bed, {"label": "2"})
        with self.assertRaises(ValidationError):
            w.update_bed(self.admin, self.bed, {"label": "   "})

    def test_bed_can_be_taken_out_of_service_and_returned(self):
        w.set_bed_status(self.admin, self.bed, "OUT_OF_SERVICE", reason="Broken headboard")
        self.bed.refresh_from_db()
        self.assertEqual(self.bed.status, "OUT_OF_SERVICE")
        w.set_bed_status(self.admin, self.bed, "VACANT")
        self.bed.refresh_from_db()
        self.assertEqual(self.bed.status, "VACANT")

    def test_occupied_bed_cannot_be_taken_out_of_service(self):
        self.admit()
        self.bed.refresh_from_db()
        with self.assertRaises(ValidationError):
            w.set_bed_status(self.admin, self.bed, "OUT_OF_SERVICE", reason="Not now")

    def test_setup_page_offers_the_edit_controls(self):
        client = Client()
        client.force_login(self.admin)
        body = client.get(reverse("wards:setup")).content.decode()
        self.assertIn(reverse("wards:toggle_ward", args=[self.ward.pk]), body)
        self.assertIn(reverse("wards:update_bed", args=[self.bed.pk]), body)
        self.assertIn("Take out of service", body)

    def test_toggle_view_deactivates_an_empty_ward(self):
        client = Client()
        client.force_login(self.admin)
        client.post(reverse("wards:toggle_ward", args=[self.ward.pk]), {"active": ""})
        self.ward.refresh_from_db()
        self.assertFalse(self.ward.active)
