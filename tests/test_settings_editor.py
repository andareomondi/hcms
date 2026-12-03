import ast

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from unittest import mock

import rules
from core.models import AuditEvent
from core.settings_editor import _can_edit
from rules import writer


def _exec_rules(text):
    namespace = {}
    exec(compile(text, "rules.py", "exec"), namespace)
    return namespace


class RewriteTests(SimpleTestCase):
    def test_round_trip_keeps_every_editable_value(self):
        text = writer.RULES_PATH.read_text(encoding="utf-8")
        for name in rules.editable_section_names():
            new_text = writer.rewrite(text, name, rules.current_section(name))
            self.assertEqual(_exec_rules(new_text)[name], rules.current_section(name), name)

    def test_only_the_named_section_changes(self):
        text = writer.RULES_PATH.read_text(encoding="utf-8")
        new_value = {**rules.current_section("SHIFT"), "max_hours": 12}
        new_text = writer.rewrite(text, "SHIFT", new_value)
        self.assertEqual(_exec_rules(new_text)["SHIFT"]["max_hours"], 12)
        before, after = _exec_rules(text), _exec_rules(new_text)
        self.assertEqual(before["REGISTRATION"], after["REGISTRATION"])
        self.assertEqual(before["EMAIL"], after["EMAIL"])

    def test_header_comments_survive(self):
        text = writer.RULES_PATH.read_text(encoding="utf-8")
        new_text = writer.rewrite(text, "REGISTRATION", rules.current_section("REGISTRATION"))
        self.assertIn("REGISTRATION = {  # SUPERUSER_ONLY", new_text)
        ast.parse(new_text)


class PermissionTests(SimpleTestCase):
    def test_superusers_edit_everything(self):
        user = mock.Mock(is_superuser=True)
        self.assertTrue(_can_edit(user, "REGISTRATION"))

    def test_admins_edit_only_admin_sections(self):
        user = mock.Mock(is_superuser=False)
        with mock.patch("core.settings_editor.has_capability", return_value=True):
            self.assertTrue(_can_edit(user, "SHIFT"))
            self.assertFalse(_can_edit(user, "REGISTRATION"))


class SettingsViewTests(TestCase):
    def setUp(self):
        self.root = get_user_model().objects.create_superuser(
            email="root@example.test", password="a-long-test-password-123", first_name="Root", last_name="Admin")
        self.client.force_login(self.root)
        self.original_shift = rules.current_section("SHIFT")
        self.addCleanup(writer.apply, "SHIFT", {"max_hours": self.original_shift["max_hours"]})

    def _post_shift(self, max_hours):
        return self.client.post(reverse("core:settings"), {
            "section": "SHIFT", "max_hours": max_hours,
            "min_rest_hours": self.original_shift["min_rest_hours"],
            "max_locations_at_once": self.original_shift["max_locations_at_once"],
            "standard_hours": self.original_shift["standard_hours"],
        })

    def test_valid_change_saves_immediately_and_is_audited(self):
        response = self._post_shift(12)
        self.assertRedirects(response, reverse("core:settings"))
        self.assertEqual(rules.shift_max_hours(), 12)
        self.assertTrue(AuditEvent.objects.filter(action="rules.changed",
                                                  detail__section="SHIFT", detail__after__max_hours=12).exists())

    def test_invalid_change_is_refused_and_file_unchanged(self):
        response = self._post_shift(0)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(rules.shift_max_hours(), self.original_shift["max_hours"])

    def test_registration_can_be_opened_and_closed(self):
        original = rules.current_section("REGISTRATION")
        self.addCleanup(writer.apply, "REGISTRATION", original)
        self.client.post(reverse("core:settings"), {"section": "REGISTRATION", "open": "on", "auto_close_hours": 72})
        self.assertTrue(rules.registration_open())
        self.client.post(reverse("core:settings"), {"section": "REGISTRATION", "auto_close_hours": 72})
        self.assertFalse(rules.registration_open())

    def test_plain_user_cannot_open_the_settings(self):
        plain = get_user_model().objects.create_user(email="plain@example.test", password="a-long-test-password-123")
        self.client.force_login(plain)
        self.assertEqual(self.client.get(reverse("core:settings")).status_code, 403)
        self.assertEqual(self._post_shift(3).status_code, 403)
        self.assertEqual(rules.shift_max_hours(), self.original_shift["max_hours"])
