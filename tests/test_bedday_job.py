from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase

from core import jobs, scheduler
from rules import Role
from tests.helpers import staff_member


def _unwrapped():
    """The scheduler wrapper closes the connection, which would break the test transaction, so call the body directly."""
    return getattr(jobs.post_bed_days, "__wrapped__", jobs.post_bed_days)


class BedDayJobTests(TestCase):
    def test_job_is_registered_in_scheduler(self):
        ids = [job_id for job_id, _fn, _trigger in scheduler.build_schedule()]
        self.assertIn("post_bed_days", ids)

    def test_no_capable_user_is_a_logged_no_op(self):
        empty = get_user_model().objects.none()
        with mock.patch.object(jobs, "users_with_capability", return_value=empty):
            with self.assertLogs("hcms.cron", level="ERROR") as logs:
                result = _unwrapped()()
        self.assertEqual(result, 0)
        self.assertTrue(any("BEDDAY_POST" in m for m in logs.output))

    def test_job_runs_as_capable_user_and_second_run_posts_nothing(self):
        staff_member("billing-job@example.test", Role.BILLING)
        run = _unwrapped()
        with mock.patch("wards.services.post_bed_days", return_value=0) as svc:
            run()
        self.assertEqual(svc.call_count, 1)
        self.assertEqual(svc.call_args[0][0].email, "billing-job@example.test")
        # Real run with no admissions: nothing is charged, and repeating it changes nothing.
        self.assertEqual(run(), 0)
        self.assertEqual(run(), 0)
