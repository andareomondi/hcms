"""
Scheduled jobs (cron). Each job is idempotent: running it twice does not double its effect.
Times and intervals come from rules.SCHEDULE, which is read in core/scheduler.py.
"""
import logging
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.utils import timezone
from django_apscheduler import util
from django_apscheduler.models import DjangoJobExecution

import rules
from clocking.models import CapacityFlag, ShiftSession
from clocking.services import auto_close_overdue
from notifications.services import notify
from rules import Cap, NotifKind
from staff.models import RegistrationRequest
from staff.permissions import users_with_capability

from .models import AuditEvent

logger = logging.getLogger("hcms.cron")


def _staff_name(session):
    return f"{session.staff.user.get_full_name()} ({session.staff.employee_id})"


@util.close_old_connections
def triage_long_waits():
    from triage.services import long_wait_alerts
    return long_wait_alerts()


def close_overdue_shifts():
    """Every few minutes: closes shifts at the 15-hour cap, tells the staff member and the admins."""
    closed = auto_close_overdue()
    if closed:
        staff_users = [s.staff.user for s in closed]
        for session in closed:
            notify([session.staff.user], NotifKind.SHIFT_AUTO_CLOSED,
                   f"Your shift was closed automatically at the {rules.shift_max_hours()}-hour limit. "
                   "If you worked longer, tell your supervisor.", link="/clocking/")
        names = ", ".join(_staff_name(s) for s in closed[:5])
        more = "" if len(closed) <= 5 else f" and {len(closed) - 5} more"
        notify(users_with_capability(Cap.DASHBOARD_ADMIN), NotifKind.SHIFT_AUTO_CLOSED,
               f"{len(closed)} shift(s) closed automatically: {names}{more}.", link="/clocking/locations/")
        logger.info("Auto-closed %s shift(s)", len(closed))
    return len(closed)


@util.close_old_connections
def post_bed_days():
    """
    Daily just after midnight: posts yesterday's and today's bed-day charges for every admitted patient. Runs as the
    first active user holding the bed-day posting capability, so the audit trail shows who it ran as. If nobody holds
    it, administrators are told. Idempotent: a day is charged once, so a retry or a second run changes nothing.
    """
    from wards import services as wards
    from django.core.exceptions import ValidationError
    actors = list(users_with_capability(Cap.BEDDAY_POST).order_by("pk")[:1])
    if not actors:
        # No notification kind fits this alert, so it is logged at error level for the server's log monitoring.
        logger.error("Bed-day posting skipped: no active user holds BEDDAY_POST")
        return 0
    try:
        posted = wards.post_bed_days(actors[0])
    except ValidationError as exc:
        logger.error("Bed-day posting failed: %s", exc)
        raise
    logger.info("Bed-day charges posted: %s", posted)
    return posted


@util.close_old_connections
def registration_window_check():
    """Hourly: records once when the registration window has passed its auto-close time."""
    cfg = rules.REGISTRATION
    if not cfg["open"] or not cfg["opened_at"] or rules.registration_open():
        return False
    already = AuditEvent.objects.filter(action="registration.window_closed",
                                        detail__opened_at=cfg["opened_at"]).exists()
    if already:
        return False
    from core.audit import log_action
    log_action(None, "registration.window_closed", detail={"opened_at": cfg["opened_at"]})
    notify(users_with_capability(Cap.STAFF_APPROVE), NotifKind.REGISTRATION_WINDOW_CLOSED,
           "Staff registration closed automatically after its time window. Reopen it in the rules if needed.",
           link="/staff/queue/")
    return True


@util.close_old_connections
def shift_summary_digest():
    """Daily: a short summary of automatic closes and full-location flags in the last 24 hours."""
    since = timezone.now() - timedelta(hours=24)
    auto = ShiftSession.objects.filter(status="AUTO_CLOSED", ended_at__gte=since).count()
    flags = CapacityFlag.objects.filter(raised_at__gte=since).count()
    on_shift = ShiftSession.objects.filter(status="OPEN").count()
    if auto or flags:
        notify(users_with_capability(Cap.DASHBOARD_ADMIN), NotifKind.SHIFT_SUMMARY,
               f"Last 24 hours: {auto} shift(s) closed automatically, {flags} full-location flag(s), "
               f"{on_shift} on shift now.", link="/clocking/locations/")
    return auto, flags


@util.close_old_connections
def pending_registrations_digest():
    """Daily: reminds approvers when registration requests are waiting."""
    pending = RegistrationRequest.objects.filter(status="PENDING").count()
    if pending:
        notify(users_with_capability(Cap.STAFF_APPROVE), NotifKind.REGISTRATION_PENDING,
               f"{pending} staff registration request(s) are waiting for review.", link="/staff/queue/")
    return pending


@util.close_old_connections
def daily_db_backup():
    """Daily database backup with the same clean-up rule as before (keeps the newest rules.schedule backup_keep)."""
    try:
        if not settings.DEBUG and not settings.HCMS_BACKUP_GPG_RECIPIENT:
            raise RuntimeError("HCMS_BACKUP_GPG_RECIPIENT is not set; refusing to write an unencrypted backup.")
        call_command("dbbackup", clean=True, encrypt=True)
        logger.info("Daily database backup completed.")
        return True
    except Exception as exc:  # the scheduler must keep running
        logger.error("Database backup failed: %s", exc)
        notify(get_user_model().objects.filter(is_superuser=True, is_active=True), NotifKind.BACKUP_FAILED,
               f"The daily database backup failed: {str(exc)[:200]}", link="/administration/")
        return False


@util.close_old_connections
def weekly_job_log_cleanup():
    """Weekly: removes scheduler run logs older than rules.schedule job_log_max_age_days."""
    max_age_days = rules.schedule_setting("job_log_max_age_days")
    DjangoJobExecution.objects.delete_old_job_executions(timedelta(days=max_age_days).total_seconds())


def radiology_unreported_alerts():
    from radiology.services import unreported_alerts
    return unreported_alerts()


def unpaid_charge_alerts():
    """Tells the desk and the ward staff on duty about admitted patients who still owe money. Runs hourly."""
    from billing import services as billing_services
    from clocking.models import ShiftSession
    from notifications.services import notify
    from rules import NotifKind, Role
    from wards.models import Admission

    recipients = {}
    for session in ShiftSession.objects.filter(status="OPEN", role__in=[Role.NURSE, Role.RECEPTION]) \
            .select_related("staff__user"):
        recipients.setdefault(session.staff.user_id, session.staff.user)
    if not recipients:
        return 0
    sent = 0
    for admission in Admission.objects.filter(status__in=Admission.ACTIVE).select_related("encounter__patient"):
        owing = billing_services.balance(admission.billing_encounter)
        if owing <= 0:
            continue
        notify(list(recipients.values()), kind=NotifKind.UNPAID_CHARGES,
               message=f"{admission.encounter.patient.hospital_number} is admitted and owes KES {owing}.",
               link="")
        sent += 1
    return sent
