from datetime import date
from unittest import mock

from django.test import TestCase
from django.urls import reverse

import rules
from access.testing import make_staff
from core.pagination import keep_query
from patients import services as s
from patients.models import Patient
from tests.helpers import staff_member


class PageSizeRuleTests(TestCase):
    def test_default_is_thirty(self):
        self.assertEqual(rules.page_size(), 30)

    def test_never_more_than_thirty_even_if_settings_say_so(self):
        with mock.patch("rules.current_section", return_value={"PAGE_SIZE": 99}):
            self.assertEqual(rules.page_size(), 30)


class KeepQueryTests(TestCase):
    def test_page_numbers_are_removed_and_filters_kept(self):
        from django.test import RequestFactory
        request = RequestFactory().get("/x/", {"last_name": "Doe", "page": "3", "consents_page": "2"})
        self.assertEqual(keep_query(request), "last_name=Doe")


class RegistryPagingTests(TestCase):
    def setUp(self):
        self.user = staff_member("rec@hcms.test", "RECEPTION").user
        for i in range(35):
            s.create_patient(self.user, first_name=f"Pat{i}", last_name="Doe", sex="F", date_of_birth=date(1990, 1, 1))
        self.client.force_login(self.user)

    def test_registry_search_pages_thirty_at_a_time(self):
        first = self.client.get(reverse("patients:home"), {"q": "Doe"})
        self.assertEqual(len(first.context["rows"].object_list), 30)
        self.assertEqual(first.context["rows"].paginator.num_pages, 2)
        second = self.client.get(reverse("patients:home"), {"q": "Doe", "page": 2})
        self.assertEqual(len(second.context["rows"].object_list), 5)
        self.assertContains(second, "q=Doe&amp;page=1")

    def test_registry_lists_patients_before_any_search(self):
        r = self.client.get(reverse("patients:home"))
        self.assertEqual(len(r.context["rows"].object_list), 30)
        self.assertEqual(r.context["rows"].paginator.count, 35)
        self.assertContains(r, "Every patient is listed")

    def test_manage_list_pages(self):
        admin = make_staff(admin=True)
        self.client.force_login(admin)
        r = self.client.get(reverse("patients:manage"), {"page": 2})
        self.assertEqual(len(r.context["rows"].object_list), 5)
        self.assertEqual(Patient.objects.count(), 35)

    def test_detail_tables_page_independently(self):
        p = Patient.objects.first()
        for i in range(32):
            s.record_consent(make_staff(admin=True), p, {"given_by_name": f"G{i}", "relationship": "MOTHER",
                                                        "identification": "ID"})
        r = self.client.get(reverse("patients:detail", args=[p.pk]), {"consents_page": 2})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.context["consents"].object_list), 2)  # 32 records: 30 then 2
        self.assertEqual(r.context["identifiers"].number, 1)
