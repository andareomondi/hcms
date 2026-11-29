"""Test helpers for the browser authorisation tests."""
from django.contrib.auth import get_user_model

_count = 0
PASSWORD = "x-test-password-123"


def make_staff(admin=False, email=None, password=PASSWORD):
    """
    An active user with a real account. admin=True gives a superuser, which holds every
    administrative capability (see staff.permissions.has_capability).
    """
    global _count
    _count += 1
    User = get_user_model()
    user = User.objects.create_user(email=email or f"user{_count}@hospital.local", password=password)
    if admin:
        user.is_superuser = True
        user.is_staff = True
        user.save(update_fields=["is_superuser", "is_staff"])
    return user
