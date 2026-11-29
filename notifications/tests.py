from django.test import TestCase

from notifications.models import Notification
from notifications.services import mark_all_read, notify, unread_for
from rules import NotifKind
from tests.helpers import ensure_counter, staff_member
from rules import Role


class NotificationServiceTests(TestCase):
    def setUp(self):
        ensure_counter()
        self.user = staff_member("n1@hospital.local", Role.DOCTOR).user

    def test_notify_writes_one_row_per_recipient(self):
        other = staff_member("n2@hospital.local", Role.NURSE).user
        self.assertEqual(notify([self.user, other], NotifKind.SHIFT_SUMMARY, "Hello"), 2)
        self.assertEqual(Notification.objects.count(), 2)

    def test_mark_all_read_clears_the_unread_count(self):
        notify([self.user], NotifKind.SHIFT_SUMMARY, "One")
        notify([self.user], NotifKind.SHIFT_SUMMARY, "Two")
        mark_all_read(self.user)
        self.assertEqual(unread_for(self.user).count(), 0)
