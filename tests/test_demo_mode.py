from datetime import timedelta
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, RequestFactory
from django.utils import timezone

import rules
from access import demo_mode
from access.models import DemoModeGrant
from access.audit_actions import AuditAction
from core.models import AuditEvent
from rules import Cap
from staff.permissions import capabilities_for_user, has_capability

User = get_user_model()


def make_user(username, superuser=True):
    kwargs = {User.USERNAME_FIELD: username}
    user = User.objects.create_user(password="x-test-password-1", **kwargs)
    user.is_superuser = superuser
    user.is_staff = superuser
    user.save()
    return user


class DemoModeTests(TestCase):
    def setUp(self):
        self.admin = make_user("boss@hospital.example")
        self.plain = make_user("nurse@hospital.example", superuser=False)

    def test_grant_defaults_to_48_hours(self):
        row = demo_mode.grant(self.admin, operator="ops")
        span = row.expires_at - timezone.now()
        self.assertGreater(span, timedelta(hours=47, minutes=59))
        self.assertLessEqual(span, timedelta(hours=48))

    def test_hours_above_48_are_refused(self):
        with self.assertRaises(demo_mode.DemoModeError):
            demo_mode.grant(self.admin, hours=49)

    def test_only_superusers_can_be_granted(self):
        with self.assertRaises(demo_mode.DemoModeError):
            demo_mode.grant(self.plain)
        self.assertFalse(DemoModeGrant.objects.exists())

    def test_grant_gives_every_capability_including_doctor_level(self):
        demo_mode.grant(self.admin)
        caps = capabilities_for_user(self.admin)
        self.assertIn(Cap.CLINICAL_CONSULT, caps)
        self.assertIn(Cap.CLINICAL_ADMIT, caps)
        self.assertTrue(has_capability(self.admin, Cap.CLINICAL_ADMIT))
        self.assertTrue(has_capability(self.admin, Cap.BILLING_PAY))

    def test_expired_grant_gives_no_extra_capabilities(self):
        DemoModeGrant.objects.create(user=self.admin, expires_at=timezone.now() - timedelta(minutes=1),
                                     granted_by="ops")
        self.assertFalse(demo_mode.is_active(self.admin))
        self.assertNotIn(Cap.CLINICAL_CONSULT, capabilities_for_user(self.admin))
        self.assertFalse(has_capability(self.admin, Cap.CLINICAL_ADMIT))

    def test_no_grant_means_no_demo_capabilities(self):
        self.assertFalse(demo_mode.is_active(self.admin))
        self.assertNotIn(Cap.CLINICAL_CONSULT, capabilities_for_user(self.admin))

    def test_revoke_ends_demo_mode_and_is_audited(self):
        demo_mode.grant(self.admin, operator="ops")
        self.assertEqual(demo_mode.revoke(self.admin, operator="ops"), 1)
        self.assertFalse(demo_mode.is_active(self.admin))
        self.assertTrue(AuditEvent.objects.filter(action=AuditAction.DEMO_MODE_REVOKED).exists())

    def test_grant_is_audited(self):
        demo_mode.grant(self.admin, operator="ops")
        self.assertTrue(AuditEvent.objects.filter(action=AuditAction.DEMO_MODE_GRANTED).exists())

    def test_a_new_grant_replaces_the_old_one(self):
        demo_mode.grant(self.admin, operator="ops")
        demo_mode.grant(self.admin, hours=2, operator="ops")
        self.assertEqual(DemoModeGrant.objects.filter(revoked_at__isnull=True).count(), 1)

    def test_changes_made_in_demo_mode_are_audited(self):
        demo_mode.grant(self.admin, operator="ops")
        request = RequestFactory().post("/billing/refunds/")
        request.user = self.admin
        from django.http import HttpResponse
        demo_mode.DemoModeAuditMiddleware(lambda r: HttpResponse(status=200))(request)
        self.assertTrue(AuditEvent.objects.filter(action=AuditAction.DEMO_MODE_ACTION).exists())

    def test_reads_are_not_audited_as_changes(self):
        demo_mode.grant(self.admin, operator="ops")
        request = RequestFactory().get("/")
        request.user = self.admin
        from django.http import HttpResponse
        demo_mode.DemoModeAuditMiddleware(lambda r: HttpResponse(status=200))(request)
        self.assertFalse(AuditEvent.objects.filter(action=AuditAction.DEMO_MODE_ACTION).exists())


class DemoModeCommandTests(TestCase):
    def setUp(self):
        self.admin = make_user("boss@hospital.example")

    def run_cmd(self, *args):
        out = StringIO()
        call_command("demo_mode", *args, stdout=out)
        return out.getvalue()

    def test_grant_status_revoke_cycle(self):
        self.run_cmd("grant", "--user", "boss@hospital.example")
        self.assertIn("until", self.run_cmd("status", "--user", "boss@hospital.example"))
        self.run_cmd("revoke", "--user", "boss@hospital.example")
        self.assertIn("not active", self.run_cmd("status", "--user", "boss@hospital.example"))

    def test_command_refuses_more_than_48_hours(self):
        with self.assertRaises(CommandError):
            self.run_cmd("grant", "--user", "boss@hospital.example", "--hours", "72")

    def test_command_refuses_unknown_user(self):
        with self.assertRaises(CommandError):
            self.run_cmd("grant", "--user", "nobody@hospital.example")
