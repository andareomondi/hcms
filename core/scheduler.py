"""
Starts the cron jobs for the web process, the same way the legacy project did:
BackgroundScheduler on the Django job store. Times come from rules.SCHEDULE.

Only one process runs the schedule. Gunicorn starts several workers, so a Postgres advisory
lock decides which worker owns the schedule. Other workers skip it.
"""
import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from django.conf import settings
from django.db import connection
from django_apscheduler.jobstores import DjangoJobStore

import rules

from . import jobs

logger = logging.getLogger("hcms.cron")

LEADER_LOCK_KEY = 746_201_001
_leader_connection = None  # kept open so the advisory lock lasts for the life of the process


def _trigger(cfg):
    if "every_minutes" in cfg:
        return IntervalTrigger(minutes=cfg["every_minutes"])
    return CronTrigger(**cfg)


def build_schedule():
    """(job id, function, trigger) for every cron job. The single list the tests check."""
    s = rules.schedule
    return [
        ("close_overdue_shifts", jobs.close_overdue_shifts, _trigger(s("close_overdue_shifts"))),
        ("unpaid_charge_alerts", jobs.unpaid_charge_alerts, _trigger(s("unpaid_charge_alerts"))),
        ("triage_long_waits", jobs.triage_long_waits, _trigger(s("triage_long_waits"))),
        ("radiology_unreported_alerts", jobs.radiology_unreported_alerts, _trigger(s("radiology_unreported_alerts"))),
        ("registration_window_check", jobs.registration_window_check, _trigger(s("registration_window_check"))),
        ("post_bed_days", jobs.post_bed_days, _trigger(s("post_bed_days"))),
        ("shift_summary_digest", jobs.shift_summary_digest, _trigger(s("shift_summary_digest"))),
        ("pending_registrations_digest", jobs.pending_registrations_digest,
         _trigger(s("pending_registrations_digest"))),
        ("daily_db_backup", jobs.daily_db_backup, _trigger(s("daily_db_backup"))),
        ("weekly_job_log_cleanup", jobs.weekly_job_log_cleanup, _trigger(s("weekly_job_log_cleanup"))),
    ]


def _acquire_leader():
    global _leader_connection
    if connection.vendor != "postgresql":
        return True
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [LEADER_LOCK_KEY])
        acquired = cursor.fetchone()[0]
    if acquired:
        _leader_connection = connection.connection
    return acquired


def start():
    if not settings.SCHEDULER_ENABLED:
        logger.info("Scheduler disabled (SCHEDULER_ENABLED=false).")
        return None
    if not _acquire_leader():
        logger.info("Another process already runs the scheduler; this one will not.")
        return None
    scheduler = BackgroundScheduler(timezone=settings.TIME_ZONE)
    scheduler.add_jobstore(DjangoJobStore(), "default")
    for job_id, func, trigger in build_schedule():
        scheduler.add_job(func, trigger=trigger, id=job_id, max_instances=1, replace_existing=True)
    scheduler.start()
    logger.info("Scheduler started with %s jobs.", len(build_schedule()))
    return scheduler


def running_elsewhere():
    """True when some process holds the scheduler's leader lock (PostgreSQL only; otherwise unknown)."""
    if connection.vendor != "postgresql":
        return None
    with connection.cursor() as cursor:
        cursor.execute("SELECT EXISTS (SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND granted)")
        return bool(cursor.fetchone()[0])
