from datetime import date

from django.test import TestCase
from django.urls import reverse

from access.testing import make_staff
from patients import services as s
from tests.helpers import staff_member


class RegistrySearchTests(TestCase):
    def setUp(self):
        self.user = staff_member("rec@hcms.test", "RECEPTION").user
        self.jane = s.create_patient(self.user, first_name="Jane", last_name="Doe", sex="F",
                                     date_of_birth=date(1990, 1, 12), phone="0712345678",
                                     identifiers=[("NATIONAL_ID", "12345678")])
        self.john = s.create_patient(self.user, first_name="John", last_name="Otieno", sex="M",
                                     date_of_birth=date(1975, 6, 1), phone="0722000111")
        self.client.force_login(self.user)

    def found(self, query):
        return [r["patient"].pk for r in self.client.get(reverse("patients:home"), {"q": query}).context["rows"]]

    def test_matches_name(self):
        self.assertEqual(self.found("otieno"), [self.john.pk])

    def test_matches_hospital_number(self):
        self.assertEqual(self.found(self.jane.hospital_number.split("#")[0]), [self.jane.pk])

    def test_matches_national_id_with_or_without_spaces(self):
        self.assertEqual(self.found("12 345 678"), [self.jane.pk])

    def test_matches_phone_with_local_format(self):
        self.assertEqual(self.found("0722000"), [self.john.pk])

    def test_matches_date_of_birth(self):
        self.assertEqual(self.found("1990-01-12"), [self.jane.pk])
        self.assertEqual(self.found("12/01/1990"), [self.jane.pk])

    def test_words_narrow_the_list(self):
        self.assertEqual(self.found("jane doe"), [self.jane.pk])
        self.assertEqual(self.found("jane otieno"), [])

    def test_empty_search_lists_everyone(self):
        self.assertEqual(sorted(self.found("")), sorted([self.jane.pk, self.john.pk]))

    def test_htmx_request_gets_only_the_results(self):
        r = self.client.get(reverse("patients:home"), {"q": "jane"}, HTTP_HX_REQUEST="true")
        self.assertTemplateUsed(r, "patients/_results.html")
        self.assertTemplateNotUsed(r, "patients/home.html")

    def test_voided_hidden_from_reception(self):
        s.set_status(make_staff(admin=True), self.john, "VOIDED", "Created in error")
        self.assertEqual(self.found("otieno"), [])
        self.client.force_login(make_staff(admin=True))
        self.assertEqual(self.found("otieno"), [self.john.pk])

    def test_detail_page_renders_new_layout(self):
        r = self.client.get(reverse("patients:detail", args=[self.jane.pk]))
        self.assertContains(r, "Identifiers &amp; contact")
        self.assertContains(r, "Allergies")
