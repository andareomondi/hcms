"""A location correction is a new row. The row it replaces keeps its fields and is only marked superseded."""
from django.core.exceptions import ValidationError
from django.test import TestCase

from access.testing import make_staff
from clocking import services as clocking
from clocking.models import Location
from rules import Role
from tests.helpers import department, location, staff_member


class LocationRevisionTests(TestCase):
    def setUp(self):
        self.dept = department("CLINIC")
        self.old = location("R1", self.dept, capacity=2)
        self.admin = make_staff(admin=True)

    def _data(self, **changes):
        data = {"site": self.old.site, "level": None, "parent": None, "department": self.dept,
                "kind": self.old.kind, "name": "Renamed room", "code": "R1", "capacity": 4, "is_active": True}
        data.update(changes)
        return data

    def test_a_correction_adds_a_row_and_leaves_the_old_row_intact(self):
        before = {f: getattr(self.old, f) for f in ["name", "code", "capacity", "kind", "department_id"]}
        new = clocking.revise_location(self.old, self._data(), self.admin)
        self.old.refresh_from_db()
        self.assertNotEqual(new.pk, self.old.pk)
        self.assertEqual(new.supersedes_id, self.old.pk)
        self.assertIsNotNone(self.old.superseded_at)
        self.assertEqual({f: getattr(self.old, f) for f in before}, before)
        self.assertEqual(new.name, "Renamed room")
        self.assertEqual(new.capacity, 4)

    def test_only_current_versions_are_listed(self):
        new = clocking.revise_location(self.old, self._data(), self.admin)
        self.assertEqual(list(Location.current.filter(code="R1")), [new])
        self.assertEqual(Location.objects.filter(code="R1").count(), 2)

    def test_the_replaced_version_cannot_be_clocked_into(self):
        nurse = staff_member("nurse.rev@hospital.local", Role.NURSE, dept=self.dept)
        clocking.revise_location(self.old, self._data(), self.admin)
        self.old.refresh_from_db()
        with self.assertRaises(ValidationError):
            clocking.clock_in(nurse, role=Role.NURSE, location=self.old)

    def test_revising_twice_from_the_old_version_is_refused(self):
        clocking.revise_location(self.old, self._data(), self.admin)
        with self.assertRaises(ValidationError):
            clocking.revise_location(self.old, self._data(name="Again"), self.admin)

    def test_the_code_stays_unique_among_current_versions(self):
        location("R2", self.dept)
        from django.db import IntegrityError, transaction
        with self.assertRaises(IntegrityError), transaction.atomic():
            Location.objects.create(site=self.old.site, department=self.dept, kind=self.old.kind,
                                    name="Clash", code="R2", capacity=1)
