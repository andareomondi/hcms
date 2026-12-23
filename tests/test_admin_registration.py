from django.test import TestCase
from django.contrib import admin
from django.apps import apps
from django.contrib.auth import get_user_model

class AdminRegistrationSmoke(TestCase):
    def test_every_app_model_is_registered(self):
        skip = {"admin", "auth", "contenttypes", "sessions"}
        missing = [m.__name__ for m in apps.get_models()
                   if m not in admin.site._registry and m._meta.app_label not in skip
                   and not m.__name__.startswith("Historical")]  # simple-history tables are generated
        self.assertEqual(missing, [])

    def test_readonly_admin_refuses_add_and_delete(self):
        from patients.models import PatientNumberCounter
        ma = admin.site._registry[PatientNumberCounter]
        from django.test import RequestFactory
        req = RequestFactory().get("/")
        req.user = get_user_model().objects.create_superuser("adm@x.test", "pw-long-enough-123")
        self.assertFalse(ma.has_add_permission(req))
        self.assertFalse(ma.has_delete_permission(req))
