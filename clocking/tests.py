from datetime import date, timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

import rules
from clocking import services
from clocking.models import CapacityFlag, LocationStay, ShiftSession
from rules import DeptKind, LocKind, Role
from tests.helpers import department, ensure_counter, location, staff_member


class ClockingBase(TestCase):
    def setUp(self):
        ensure_counter()
        self.clinic = department("CLINIC", DeptKind.CLINICAL, "Clinic")
        self.lab = department("LAB", DeptKind.DIAGNOSTIC, "Laboratory")
        self.room = location("CLIN-3", self.clinic, capacity=1, kind=LocKind.ROOM)
        self.waiting = location("CLIN-WAIT", self.clinic, capacity=2, kind=LocKind.WAITING_AREA)
        self.doc = staff_member("doc@hospital.local", Role.DOCTOR, dept=self.clinic)
        self.t0 = timezone.now().replace(microsecond=0)


class ClockInRuleTests(ClockingBase):
    def test_clock_in_creates_session_and_stay(self):
        session = services.clock_in(self.doc, role=Role.DOCTOR, location=self.room, now=self.t0)
        self.assertEqual(session.status, "OPEN")
        self.assertEqual(LocationStay.objects.filter(session=session, to_at__isnull=True).count(), 1)

    def test_cannot_clock_in_twice(self):
        services.clock_in(self.doc, role=Role.DOCTOR, location=self.room, now=self.t0)
        with self.assertRaises(ValidationError):
            services.clock_in(self.doc, role=Role.DOCTOR, location=self.waiting, now=self.t0)

    def test_location_must_be_in_own_department(self):
        lab_bench = location("LAB-B1", self.lab, capacity=1, kind=LocKind.LAB_BENCH)
        with self.assertRaises(ValidationError):
            services.clock_in(self.doc, role=Role.DOCTOR, location=lab_bench, now=self.t0)

    def test_role_must_be_valid_for_the_department_kind(self):
        reception = staff_member("rec@hospital.local", Role.RECEPTION, dept=self.clinic)
        lab_bench = location("LAB-B2", self.lab, capacity=1, kind=LocKind.LAB_BENCH)
        reception.departments.add(self.lab)
        with self.assertRaises(ValidationError):
            services.clock_in(reception, role=Role.RECEPTION, location=lab_bench, now=self.t0)

    def test_role_that_does_not_clock_in_is_refused(self):
        admin = staff_member("adm@hospital.local", Role.ADMIN, dept=self.clinic)
        with self.assertRaises(ValidationError):
            services.clock_in(admin, role=Role.ADMIN, location=self.room, now=self.t0)


class CapacityTests(ClockingBase):
    def test_full_location_is_flagged_and_offers_alternatives(self):
        other = staff_member("nurse@hospital.local", Role.NURSE, dept=self.clinic)
        services.clock_in(other, role=Role.NURSE, location=self.room, now=self.t0)
        second = staff_member("doc2@hospital.local", Role.DOCTOR, dept=self.clinic)
        with self.assertRaises(services.CapacityFull) as ctx:
            services.clock_in(second, role=Role.DOCTOR, location=self.room, now=self.t0)
        self.assertEqual(CapacityFlag.objects.count(), 1)
        self.assertIn(self.waiting, [alt["location"] for alt in ctx.exception.alternatives])
        self.assertFalse(ShiftSession.objects.filter(staff=second).exists())

    def test_move_to_a_location_with_space(self):
        session = services.clock_in(self.doc, role=Role.DOCTOR, location=self.room, now=self.t0)
        services.move(session, location=self.waiting, now=self.t0 + timedelta(minutes=30))
        open_stay = session.stays.get(to_at__isnull=True)
        old_stay = session.stays.get(location=self.room)
        self.assertEqual(open_stay.location, self.waiting)
        self.assertEqual(old_stay.to_at, self.t0 + timedelta(minutes=30))


class RestRuleTests(ClockingBase):
    def test_nine_hours_rest_after_clock_out(self):
        session = services.clock_in(self.doc, role=Role.DOCTOR, location=self.room, now=self.t0)
        services.clock_out(session, now=self.t0 + timedelta(hours=8))
        too_soon = self.t0 + timedelta(hours=8 + rules.shift_min_rest_hours() - 1)
        with self.assertRaises(ValidationError):
            services.clock_in(self.doc, role=Role.DOCTOR, location=self.room, now=too_soon)
        ok_time = self.t0 + timedelta(hours=8 + rules.shift_min_rest_hours())
        services.clock_in(self.doc, role=Role.DOCTOR, location=self.room, now=ok_time)


class ShiftCapTests(ClockingBase):
    def test_auto_close_at_the_cap_not_at_the_check_time(self):
        session = services.clock_in(self.doc, role=Role.DOCTOR, location=self.room, now=self.t0)
        later = self.t0 + timedelta(hours=rules.shift_max_hours() + 5)
        closed = services.auto_close_overdue(now=later)
        session.refresh_from_db()
        self.assertEqual(len(closed), 1)
        self.assertEqual(session.status, "AUTO_CLOSED")
        self.assertEqual(session.ended_at, self.t0 + timedelta(hours=rules.shift_max_hours()))

    def test_shift_within_the_cap_is_left_open(self):
        services.clock_in(self.doc, role=Role.DOCTOR, location=self.room, now=self.t0)
        self.assertEqual(services.auto_close_overdue(now=self.t0 + timedelta(hours=2)), [])
        self.assertEqual(ShiftSession.objects.filter(status="OPEN").count(), 1)

    def test_clocking_out_after_the_cap_is_recorded_as_auto_closed(self):
        session = services.clock_in(self.doc, role=Role.DOCTOR, location=self.room, now=self.t0)
        services.clock_out(session, now=self.t0 + timedelta(hours=20))
        session.refresh_from_db()
        self.assertEqual(session.status, "AUTO_CLOSED")
        self.assertEqual(session.ended_at, self.t0 + timedelta(hours=rules.shift_max_hours()))

    def test_clocking_out_within_the_cap_is_a_normal_close(self):
        session = services.clock_in(self.doc, role=Role.DOCTOR, location=self.room, now=self.t0)
        services.clock_out(session, now=self.t0 + timedelta(hours=7))
        session.refresh_from_db()
        self.assertEqual(session.status, "CLOSED")
