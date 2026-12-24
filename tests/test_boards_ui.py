"""Board screens after the UI rework: priority text, long-wait alert, ward bed tiles and occupancy, and the
server-side refusal for roles without bed-board rights. The rework is presentation only, so these tests read
the rendered page and the context the views already supplied."""
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from tests.test_clinical_modules import Base
from triage.models import QueueEntry
from wards import services as w


class TriageBoardUITests(Base):
    def test_triage_board_shows_priority_text_and_long_wait_for_an_authorised_nurse(self):
        QueueEntry.objects.filter(encounter=self.enc).update(joined_at=timezone.now() - timedelta(minutes=45))
        self.client.force_login(self.triage_nurse)
        response = self.client.get(reverse("triage:queue"))
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn("Priority:", content)
        self.assertIn("Long wait", content)
        self.assertIn("1 patient waiting", content)
        self.assertIn("waiting 30 minutes or more", content)
        self.assertIn("Waiting queue by priority", content)

    def test_recent_arrival_is_not_flagged_as_long_wait(self):
        self.client.force_login(self.triage_nurse)
        content = self.client.get(reverse("triage:queue")).content.decode()
        self.assertIn("Priority:", content)
        self.assertNotIn("waiting 30 minutes or more", content)


class WardBoardUITests(Base):
    def setUp(self):
        super().setUp()
        self.ward = w.save_ward(self.admin, {"code": "MED", "name": "Medical"})
        self.bed = w.add_bed(self.admin, self.ward, {"label": "7"})

    def test_ward_board_shows_bed_labels_and_occupancy_for_an_authorised_user(self):
        self.client.force_login(self.nurse)
        response = self.client.get(reverse("wards:board"))
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn("Bed 7", content)
        self.assertIn("Medical", content)
        self.assertIn("Occupied", content)
        self.assertIn("Vacant", content)
        ward_row = response.context["wards"][0]
        self.assertEqual((ward_row["occupied"], ward_row["vacant"]), (0, 1))

    def test_ward_board_refuses_a_role_without_bed_board_rights(self):
        self.client.force_login(self.reception)
        self.assertEqual(self.client.get(reverse("wards:board")).status_code, 403)
