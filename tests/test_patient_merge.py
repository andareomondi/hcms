from datetime import date

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from patients import services as s
from tests.helpers import staff_member


class PatientMergeTests(TestCase):
    def setUp(self):
        self.admin = staff_member("adm@hcms.test", "ADMIN").user
        self.reception = staff_member("rec@hcms.test", "RECEPTION").user
        self.keep = s.create_patient(self.reception, first_name="Jane", last_name="Doe", sex="F",
                                     date_of_birth=date(1990, 1, 12), phone="0712345678")
        self.dup = s.create_patient(self.reception, first_name="Jane", last_name="Doe", sex="F",
                                    date_of_birth=date(1990, 1, 12), phone="0700000000")

    def test_merge_marks_duplicate_and_keeps_survivor_active(self):
        s.merge_patients(self.admin, self.dup, self.keep, "same phone, same name")
        self.assertEqual(s.current_status(self.dup), "MERGED")
        self.assertEqual(s.current_status(self.keep), "ACTIVE")
        self.assertEqual(self.dup.merged_into_links.get().survivor, self.keep)

    def test_merge_needs_a_reason_and_different_records(self):
        with self.assertRaises(ValidationError):
            s.merge_patients(self.admin, self.dup, self.keep, "  ")
        with self.assertRaises(ValidationError):
            s.merge_patients(self.admin, self.keep, self.keep, "same")

    def test_cannot_merge_twice_or_into_a_merged_record(self):
        s.merge_patients(self.admin, self.dup, self.keep, "same person")
        with self.assertRaises(ValidationError):
            s.merge_patients(self.admin, self.dup, self.keep, "again")

    def test_reception_cannot_merge(self):
        with self.assertRaises(PermissionDenied):
            s.merge_patients(self.reception, self.dup, self.keep, "same person")

    def test_merged_record_cannot_take_a_new_visit(self):
        from triage import services as triage
        s.merge_patients(self.admin, self.dup, self.keep, "same person")
        with self.assertRaises(triage.FlowError):
            triage.open_encounter(self.reception, self.dup, encounter_type=next(iter(triage.rules.encounter_types())),
                                  chief_complaint="cough")
