from django.test import SimpleTestCase, override_settings

from core import scheduler

EXPECTED_JOBS = {
    "close_overdue_shifts",
    "unpaid_charge_alerts",
    "triage_long_waits",
    "radiology_unreported_alerts",
    "registration_window_check",
    "shift_summary_digest",
    "pending_registrations_digest",
    "daily_db_backup",
    "weekly_job_log_cleanup",
    "post_bed_days",
}


class ScheduleDefinitionTests(SimpleTestCase):
    def test_every_job_is_declared_once(self):
        ids = [job_id for job_id, _func, _trigger in scheduler.build_schedule()]
        self.assertEqual(set(ids), EXPECTED_JOBS)
        self.assertEqual(len(ids), len(set(ids)))

    def test_each_job_has_a_callable_and_a_trigger(self):
        for job_id, func, trigger in scheduler.build_schedule():
            self.assertTrue(callable(func), job_id)
            self.assertIsNotNone(trigger, job_id)


class StartTests(SimpleTestCase):
    @override_settings(SCHEDULER_ENABLED=False)
    def test_start_does_nothing_when_disabled(self):
        self.assertIsNone(scheduler.start())
