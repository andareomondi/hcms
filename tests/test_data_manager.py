"""The in-app data manager: admin and superuser only, no delete, no secret or price fields,
read-only records cannot be changed, and an unmanaged model is not reachable."""
from django.test import Client, TestCase
from django.urls import reverse

from administration import data_manager as dm
from rules import DeptKind, Role
from tests.helpers import department, ensure_counter, staff_member, superuser


class DataManagerAccessTests(TestCase):
    def setUp(self):
        ensure_counter()
        clinic = department("CLINIC", DeptKind.CLINICAL, "Clinic")
        self.admin = staff_member("adm@hospital.local", Role.ADMIN, dept=clinic)
        self.nurse = staff_member("nurse@hospital.local", Role.NURSE, dept=clinic)
        self.root = superuser()
        self.models = dm.managed_models()

    def _client(self, user):
        client = Client()
        client.force_login(user)
        return client

    def test_nurse_is_refused(self):
        response = self._client(self.nurse.user).get(reverse("administration:data_index"))
        self.assertEqual(response.status_code, 403)

    def test_admin_and_superuser_can_open_the_index(self):
        for user in (self.admin.user, self.root):
            response = self._client(user).get(reverse("administration:data_index"))
            self.assertEqual(response.status_code, 200)

    def test_hub_links_to_the_data_manager_not_django_admin(self):
        response = self._client(self.admin.user).get(reverse("administration:hub"))
        self.assertContains(response, reverse("administration:data_index"))
        self.assertNotContains(response, 'href="/admin/"')

    def test_no_delete_route_is_registered(self):
        from django.urls import get_resolver
        names = [str(p.pattern) for p in get_resolver().url_patterns]
        self.assertFalse(any("delete" in n for n in names))

    def test_unmanaged_model_is_not_found(self):
        response = self._client(self.root).get(
            reverse("administration:data_list", args=["access", "backupcode"]))
        self.assertEqual(response.status_code, 404)

    def test_read_only_record_cannot_be_changed(self):
        readonly = next((key for key, (_, editable) in self.models.items() if not editable), None)
        if readonly is None:
            self.skipTest("no read-only model registered")
        app_label, model_name = readonly.split(".")
        model = self.models[readonly][0]
        obj = model.objects.first()
        if obj is None:
            self.skipTest("no sample row for the read-only model")
        response = self._client(self.root).post(
            reverse("administration:data_edit", args=[app_label, model_name, obj.pk]), {})
        self.assertEqual(response.status_code, 403)

    def test_secret_and_price_fields_are_never_offered(self):
        for key, (model, _editable) in self.models.items():
            form = dm.form_for(model)
            names = set(form.base_fields)
            self.assertFalse(names & dm.MONEY_FIELDS, key)
            for name in names:
                self.assertFalse(any(word in name for word in ("password", "secret", "token", "hash")), key)


class LowercaseLinkTests(DataManagerAccessTests):
    """The index links use lowercase model names. Every link must open its list, not a 404."""

    def test_every_index_link_opens_its_list(self):
        client = self._client(self.root)
        for key, (model, _editable) in self.models.items():
            url = reverse("administration:data_list", args=[model._meta.app_label, model._meta.model_name])
            response = client.get(url)
            self.assertEqual(response.status_code, 200, f"{key} at {url}")

    def test_theatre_stock_movement_opens_read_only(self):
        response = self._client(self.root).get("/administration/data/surgery/theatrestockmovement/")
        self.assertEqual(response.status_code, 200)


class EditPageRenderTests(DataManagerAccessTests):
    """The edit page must render for every editable record type (it once crashed on model._meta)."""

    def test_editing_a_ward_opens_the_form(self):
        from wards.models import Ward
        ward = Ward.objects.create(code="T1", name="Test ward", observation_interval_hours=4)
        response = self._client(self.root).get(
            reverse("administration:data_edit", args=["wards", "ward", ward.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Test ward")

    def test_adding_a_ward_opens_the_form(self):
        response = self._client(self.root).get(reverse("administration:data_create", args=["wards", "ward"]))
        self.assertEqual(response.status_code, 200)
