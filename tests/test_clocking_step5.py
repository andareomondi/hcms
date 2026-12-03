"""Step 5 clocking: overtime, overtime CSV, board capacity, legacy duty redirects, staffing charts."""
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from clocking import charts as clocking_charts
from clocking import services as cs
from clocking.models import ShiftSession
from rules import Role

from tests.helpers import staff_member


class ClockingStep5Tests(TestCase):
    def setUp(self):
        self.admin = staff_member("adm@hospital.local", Role.ADMIN).user
        self.nurse = staff_member("nurse@hospital.local", Role.NURSE).user
        self.staff = self.nurse.staff_profile
        now = timezone.now()
        ShiftSession.objects.create(staff=self.staff, role=Role.NURSE, status="CLOSED",
                                    started_at=now - timedelta(hours=10), ended_at=now - timedelta(hours=1))
        ShiftSession.objects.create(staff=self.staff, role=Role.NURSE, status="CLOSED",
                                    started_at=now - timedelta(hours=6), ended_at=now - timedelta(hours=2))

    def test_overtime_is_hours_beyond_the_standard_shift(self):
        rows = {r["role"]: r for r in cs.overtime_rows(days=30)}
        self.assertEqual(rows[Role.NURSE]["shifts"], 2)
        self.assertAlmostEqual(rows[Role.NURSE]["hours"], 13.0, places=1)
        self.assertAlmostEqual(rows[Role.NURSE]["overtime"], 1.0, places=1)  # 9h shift: 1h over 8, 4h shift: none

    def test_open_shifts_are_not_counted_as_overtime_yet(self):
        ShiftSession.objects.create(staff=self.staff, role=Role.NURSE, status="OPEN", started_at=timezone.now())
        rows = {r["role"]: r for r in cs.overtime_rows(days=30)}
        self.assertEqual(rows[Role.NURSE]["shifts"], 2)

    def test_overtime_csv_is_for_admins_only(self):
        self.client.force_login(self.nurse)
        self.assertEqual(self.client.get(reverse("clocking:overtime_csv")).status_code, 403)
        self.client.force_login(self.admin)
        response = self.client.get(reverse("clocking:overtime_csv"))
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Overtime hours", response.content)

    def test_board_shows_present_and_maximum_per_location(self):
        self.client.force_login(self.nurse)
        response = self.client.get(reverse("clocking:board"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("loads", response.context)

    def test_legacy_duty_board_redirects_to_clocking(self):
        response = self.client.get("/duty/board/")
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response["Location"], reverse("clocking:board"))

    def test_staffing_charts_build(self):
        for key in ("hours_by_role", "overtime_by_role"):
            spec = clocking_charts.BUILDERS[key](None)
            self.assertIn("type", spec, key)
