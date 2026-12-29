"""
Clocking rules: who may clock in, where, how many at once, rest between shifts,
the maximum shift length and automatic closing. Views call these functions only.
"""
import logging
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

import rules
from core.audit import log_action
from rules import Cap
from staff.models import StaffMember
from staff.permissions import active_role_codes

from .models import CapacityFlag, Location, LocationStay, ShiftSession

logger = logging.getLogger("hcms.clocking")


class CapacityFull(Exception):
    def __init__(self, location, present, alternatives):
        self.location = location
        self.present = present
        self.alternatives = alternatives
        super().__init__(f"{location.name} is full ({present} of {location.capacity} present).")


def _now(now):
    return now or timezone.now()


def max_shift_end(session):
    return session.started_at + timedelta(hours=rules.shift_max_hours())


def present_count(location):
    return LocationStay.objects.filter(location=location, to_at__isnull=True,
                                       session__status="OPEN").count()


def _refuse_replaced(location):
    if location.superseded_at is not None:
        raise ValidationError("That location has been changed. Choose it again from the current list.")


@transaction.atomic
def revise_location(old, data, actor):
    """
    A correction to a location. The new details are a new row that supersedes the old one. The old row
    keeps every field it had and only gets superseded_at, so history still shows what it was.
    """
    from core.audit import log_action
    old = Location.objects.select_for_update().get(pk=old.pk)
    if old.superseded_at is not None:
        raise ValidationError("This location was already changed. Open the current version.")
    fields = ["site", "level", "parent", "department", "kind", "name", "code", "capacity", "is_active"]
    now = timezone.now()
    # The old version leaves the current set first, so the new version can take its code.
    Location.objects.filter(pk=old.pk).update(superseded_at=now)
    new = Location(supersedes=old, created_at=now, **{name: data[name] for name in fields})
    new.save()
    log_action(actor, "locations.revised", new,
               {"replaces": str(old.pk), "code": new.code, "capacity": new.capacity})
    return new


def alternatives_for(location):
    """Other active locations in the same department that have room."""
    options = []
    for loc in Location.current.filter(department=location.department, is_active=True).exclude(pk=location.pk):
        count = present_count(loc)
        if count < loc.capacity:
            options.append({"location": loc, "present": count, "capacity": loc.capacity})
    return options


def _check_role_can_clock(staff, role):
    from rules import capabilities_for
    if role not in active_role_codes(staff):
        raise ValidationError("That role is not current for you.")
    if Cap.SHIFT_CLOCK not in capabilities_for(role):
        raise ValidationError("That role does not clock in.")


def _check_placement(staff, role, location):
    if not location.is_active:
        raise ValidationError("That location is not active.")
    if not staff.departments.filter(pk=location.department_id).exists():
        raise ValidationError("You can only clock in to locations in your own department.")
    if not rules.role_allowed_in_department_kind(role, location.department.kind):
        raise ValidationError(f"{rules.role_label(role)} cannot work in a "
                              f"{rules.department_kind_label(location.department.kind).lower()} department.")


def _check_rest(staff, now):
    last = (ShiftSession.objects.filter(staff=staff, status__in=["CLOSED", "AUTO_CLOSED"])
            .order_by("-ended_at").first())
    if last and last.ended_at:
        available = last.ended_at + timedelta(hours=rules.shift_min_rest_hours())
        if available > now:
            local = timezone.localtime(available)
            raise ValidationError(f"You need {rules.shift_min_rest_hours()} hours of rest after your last shift. "
                                  f"You can clock in from {local:%H:%M on %d %b}.")


def _flag_full(location, staff, present):
    alternatives = alternatives_for(location)
    CapacityFlag.objects.create(location=location, staff=staff, present_count=present,
                                capacity=location.capacity)
    log_action(staff.user, "clocking.capacity_flagged", location,
               {"present": present, "capacity": location.capacity})
    logger.warning("Location %s is full (%s of %s) - flagged for %s",
                   location.code, present, location.capacity, staff.employee_id)
    return alternatives


def clock_in(staff, *, role, location, now=None):
    now = _now(now)
    full = None
    with transaction.atomic():
        staff = StaffMember.objects.select_for_update().get(pk=staff.pk)
        if ShiftSession.objects.filter(staff=staff, status="OPEN").exists():
            raise ValidationError("You are already clocked in.")
        _check_role_can_clock(staff, role)
        _check_placement(staff, role, location)
        _check_rest(staff, now)

        location = Location.objects.select_for_update().get(pk=location.pk)
        _refuse_replaced(location)
        present = present_count(location)
        if present >= location.capacity:
            full = (present, _flag_full(location, staff, present))
        else:
            session = ShiftSession.objects.create(staff=staff, role=role, started_at=now)
            LocationStay.objects.create(session=session, location=location, from_at=now)
    if full:
        raise CapacityFull(location, full[0], full[1])
    log_action(staff.user, "clocking.clocked_in", session, {"role": role, "location": location.code})
    return session


def move(session, *, location, now=None):
    """Move an open session to another location. Ends the current stay at the moment of the move."""
    now = _now(now)
    full = None
    with transaction.atomic():
        session = ShiftSession.objects.select_for_update().get(pk=session.pk)
        if session.status != "OPEN":
            raise ValidationError("This shift is not open.")
        current = session.stays.filter(to_at__isnull=True).first()
        if current and current.location_id == location.pk:
            raise ValidationError("You are already at that location.")
        _check_placement(session.staff, session.role, location)
        location = Location.objects.select_for_update().get(pk=location.pk)
        _refuse_replaced(location)
        present = present_count(location)
        if present >= location.capacity:
            full = (present, _flag_full(location, session.staff, present))
        else:
            if current:
                current.to_at = now
                current.save(update_fields=["to_at"])
            LocationStay.objects.create(session=session, location=location, from_at=now)
    if full:
        raise CapacityFull(location, full[0], full[1])
    log_action(session.staff.user, "clocking.moved", session, {"location": location.code})
    return session


def _close(session, *, now, status, reason=""):
    end = min(now, max_shift_end(session))
    session.stays.filter(to_at__isnull=True).update(to_at=end)
    session.ended_at = end
    session.status = status
    session.auto_close_reason = reason
    session.save(update_fields=["ended_at", "status", "auto_close_reason"])
    return session


HANDOVER_FIRST = ("You still have {count} patient(s) assigned to you. Close each consultation or hand the patients "
                  "over to another doctor, then clock out.")


def assigned_patient_count(user):
    from triage.services import open_patients_for
    return open_patients_for(user).count()


def clock_out(session, *, now=None):
    now = _now(now)
    with transaction.atomic():
        session = ShiftSession.objects.select_for_update().get(pk=session.pk)
        if session.status != "OPEN":
            raise ValidationError("This shift is already closed.")
        count = assigned_patient_count(session.staff.user)
        if count:
            raise ValidationError(HANDOVER_FIRST.format(count=count))
        if now >= max_shift_end(session):
            _close(session, now=now, status="AUTO_CLOSED",
                   reason=f"Passed the {rules.shift_max_hours()}-hour limit.")
            log_action(None, "clocking.auto_closed", session, {"reason": session.auto_close_reason})
        else:
            _close(session, now=now, status="CLOSED")
            log_action(session.staff.user, "clocking.clocked_out", session)
    return session


def close_open_session_for_staff(staff, *, reason, now=None):
    now = _now(now)
    for session in ShiftSession.objects.select_for_update().filter(staff=staff, status="OPEN"):
        _close(session, now=now, status="AUTO_CLOSED", reason=reason)
        log_action(None, "clocking.auto_closed", session, {"reason": reason})


def _tell_to_hand_over(user):
    """Tells the doctor once (until they read it) that the shift is kept open for assigned patients."""
    from django.urls import reverse
    from notifications.models import Notification
    from notifications.services import notify
    from rules import NotifKind
    if Notification.objects.filter(recipient=user, kind=NotifKind.CLOCKOUT_DEFERRED, read_at__isnull=True).exists():
        return
    notify([user], NotifKind.CLOCKOUT_DEFERRED,
           "Your shift has passed its time limit, but patients are still assigned to you. You stay clocked in "
           "until you close those consultations or hand them over.",
           link=reverse("doctors_portal:dashboard"))


def auto_close_overdue(now=None):
    """Closes open shifts past the maximum length at the cap time. Returns the sessions closed. Never logs anyone out."""
    now = _now(now)
    closed = []
    for session in ShiftSession.objects.filter(status="OPEN").select_related("staff", "staff__user"):
        if now >= max_shift_end(session):
            user = session.staff.user
            if assigned_patient_count(user):
                _tell_to_hand_over(user)
                continue  # the doctor stays clocked in until the patients are closed or handed over
            with transaction.atomic():
                _close(session, now=now, status="AUTO_CLOSED",
                       reason=f"Passed the {rules.shift_max_hours()}-hour limit. Closed automatically.")
                log_action(None, "clocking.auto_closed", session, {"reason": session.auto_close_reason})
            logger.warning("Auto-closed shift %s for %s", session.pk, session.staff.employee_id)
            closed.append(session)
    return closed


# ---------------------------------------------------------------------------
# Overtime: hours worked beyond the standard shift length, per closed shift.

def shift_hours(session):
    end = session.ended_at or timezone.now()
    return (end - session.started_at).total_seconds() / 3600


def overtime_hours(session):
    return max(0.0, shift_hours(session) - rules.standard_shift_hours())


def overtime_rows(days=30, now=None):
    """Hours and overtime by role over the last `days` days, for closed shifts only."""
    from collections import defaultdict
    since = (now or timezone.now()) - timedelta(days=days)
    totals = defaultdict(lambda: {"shifts": 0, "hours": 0.0, "overtime": 0.0})
    closed = ShiftSession.objects.filter(ended_at__gte=since).exclude(status="OPEN")
    for session in closed.select_related("staff"):
        row = totals[session.role]
        row["shifts"] += 1
        row["hours"] += shift_hours(session)
        row["overtime"] += overtime_hours(session)
    return [{"role": role, **{k: round(v, 2) if isinstance(v, float) else v for k, v in data.items()}}
            for role, data in sorted(totals.items())]
