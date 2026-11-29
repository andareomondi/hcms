from django.test import TestCase

from core.audit import log_action
from core.models import AuditEvent


class AuditTests(TestCase):
    def test_log_action_writes_a_row_with_system_actor(self):
        event = log_action(None, "test.action", detail={"k": "v"})
        self.assertEqual(event.actor_name, "system")
        self.assertEqual(AuditEvent.objects.count(), 1)

    def test_audit_rows_cannot_be_changed_or_deleted(self):
        event = log_action(None, "test.action")
        event.action = "changed"
        with self.assertRaises(RuntimeError):
            event.save()
        with self.assertRaises(RuntimeError):
            event.delete()
