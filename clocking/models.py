import uuid

from django.db import models
from django.db.models import Q
from django.utils import timezone

import rules
from staff.models import Department, StaffMember


class Site(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=20, unique=True)

    def __str__(self):
        return self.name


class Level(models.Model):
    """Optional floor, wing or block. A site without floors simply has none."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    site = models.ForeignKey(Site, on_delete=models.PROTECT, related_name="levels")
    name = models.CharField(max_length=100)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "name"]
        constraints = [models.UniqueConstraint(fields=["site", "name"], name="unique_level_per_site")]

    def __str__(self):
        return f"{self.site.code} / {self.name}"


class CurrentLocationManager(models.Manager):
    """Only the versions in use now. Stays and history keep pointing at the old versions."""

    def get_queryset(self):
        return super().get_queryset().filter(superseded_at__isnull=True)


class Location(models.Model):
    """Where a person is. Capacity is set per location in the database."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    site = models.ForeignKey(Site, on_delete=models.PROTECT, related_name="locations")
    level = models.ForeignKey(Level, on_delete=models.PROTECT, null=True, blank=True, related_name="locations")
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="children")
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="locations")
    kind = models.CharField(max_length=20, choices=rules.location_kind_choices)
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=30)
    capacity = models.PositiveSmallIntegerField(default=1)
    is_active = models.BooleanField(default=True)
    # Corrections add a row, they never change one. The row a correction replaces is marked superseded.
    supersedes = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="replaced_by")
    superseded_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(default=timezone.now)

    objects = models.Manager()
    current = CurrentLocationManager()

    class Meta:
        ordering = ["site__code", "code"]
        constraints = [
            models.UniqueConstraint(fields=["site", "code"], condition=Q(superseded_at__isnull=True),
                                    name="unique_current_location_code_per_site"),
            models.CheckConstraint(condition=Q(capacity__gte=1), name="location_capacity_at_least_one"),
        ]

    def __str__(self):
        return f"{self.name} ({self.code})"


class ShiftSession(models.Model):
    """One clock-in to clock-out. Rows are closed, never edited in place."""
    STATUS = [("OPEN", "Open"), ("CLOSED", "Closed"), ("AUTO_CLOSED", "Auto-closed")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    staff = models.ForeignKey(StaffMember, on_delete=models.PROTECT, related_name="shift_sessions")
    role = models.CharField(max_length=30, choices=rules.role_choices)
    started_at = models.DateTimeField(default=timezone.now, db_index=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS, default="OPEN", db_index=True)
    auto_close_reason = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-started_at"]
        constraints = [
            models.UniqueConstraint(fields=["staff"], condition=Q(status="OPEN"), name="one_open_shift_per_staff"),
        ]

    def __str__(self):
        return f"{self.staff.employee_id} {self.started_at:%Y-%m-%d %H:%M} {self.status}"


class LocationStay(models.Model):
    """Where a person was, and from when. A move closes one stay and opens another."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(ShiftSession, on_delete=models.PROTECT, related_name="stays")
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="stays")
    from_at = models.DateTimeField(default=timezone.now, db_index=True)
    to_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-from_at"]

    def __str__(self):
        return f"{self.session_id} at {self.location} from {self.from_at:%H:%M}"


class CapacityFlag(models.Model):
    """Raised when someone tries to clock in to a full location. Admins see it on the dashboard."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="capacity_flags")
    staff = models.ForeignKey(StaffMember, on_delete=models.PROTECT, related_name="capacity_flags")
    raised_at = models.DateTimeField(default=timezone.now, db_index=True)
    present_count = models.PositiveSmallIntegerField()
    capacity = models.PositiveSmallIntegerField()
    moved_to = models.ForeignKey(Location, on_delete=models.PROTECT, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-raised_at"]

    def __str__(self):
        return f"{self.location.code} full at {self.raised_at:%H:%M}"
