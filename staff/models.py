import uuid

from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from django.db.models import Q
from django.utils import timezone

import rules


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create(self, email, password, **extra):
        if not email:
            raise ValueError("Staff accounts need an email address.")
        user = self.model(email=self.normalize_email(email).lower(), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        extra.update(is_staff=True, is_superuser=True, is_active=True)
        return self._create(email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    """Sign-in identity. Email is the login. There is no username."""
    email = models.EmailField(unique=True)
    first_name = models.CharField(max_length=150)
    last_name = models.CharField(max_length=150)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["first_name", "last_name"]
    objects = UserManager()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["email"], name="unique_staff_email")]

    def save(self, *args, **kwargs):
        self.email = self.email.lower()
        super().save(*args, **kwargs)

    def get_full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    def get_short_name(self):
        return self.first_name

    def __str__(self):
        return self.get_full_name() or self.email


class Department(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=20, unique=True)
    kind = models.CharField(max_length=20, choices=rules.department_kind_choices)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class EmployeeIdCounter(models.Model):
    """One row, one counter for everyone. Incremented only inside a locked transaction."""
    key = models.CharField(max_length=20, primary_key=True, default="global")
    value = models.PositiveIntegerField(default=0)


class StaffMember(models.Model):
    """Employment record. One per User. Carries the employee ID, which is never edited."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="staff_profile")
    employee_id = models.CharField(max_length=30, unique=True, editable=False)
    primary_department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="primary_staff")
    national_id_enc = models.TextField(blank=True, default="")  # encrypted; required at registration
    departments = models.ManyToManyField(Department, related_name="staff", blank=True)
    approved_at = models.DateTimeField(default=timezone.now)
    approved_by_name = models.CharField(max_length=200, blank=True)
    approved_by_employee_id = models.CharField(max_length=30, blank=True)
    deactivated_at = models.DateTimeField(null=True, blank=True)
    deactivation_reason = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["employee_id"]

    @property
    def is_active_employee(self):
        return self.deactivated_at is None and self.user.is_active

    def __str__(self):
        return f"{self.user.get_full_name()} ({self.employee_id})"


class RoleAssignment(models.Model):
    """A role held by a staff member for a date range. Several may be active at once."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    staff = models.ForeignKey(StaffMember, on_delete=models.PROTECT, related_name="role_assignments")
    role = models.CharField(max_length=30, choices=rules.role_choices)
    starts_on = models.DateField(default=timezone.localdate)
    ends_on = models.DateField(null=True, blank=True)
    granted_by_name = models.CharField(max_length=200, blank=True)
    granted_by_employee_id = models.CharField(max_length=30, blank=True)
    granted_at = models.DateTimeField(default=timezone.now)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-starts_on"]
        indexes = [models.Index(fields=["staff", "role"])]

    def is_current(self, today=None):
        today = today or timezone.localdate()
        if self.revoked_at is not None:
            return False
        if self.starts_on > today:
            return False
        return self.ends_on is None or self.ends_on >= today

    def __str__(self):
        return f"{self.staff.employee_id} {self.role} from {self.starts_on}"


class RegistrationRequest(models.Model):
    """
    A pending request to join. No User exists until an admin approves it.
    The password is kept only as a hash, and that hash is cleared on review.
    """
    STATUS = [("PENDING", "Pending"), ("APPROVED", "Approved"), ("DECLINED", "Declined")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField()
    first_name = models.CharField(max_length=150)
    last_name = models.CharField(max_length=150)
    password_hash = models.CharField(max_length=255, blank=True)
    national_id_enc = models.TextField(blank=True, default="")  # encrypted (HCMS_FIELD_KEY); cleared on review
    status = models.CharField(max_length=10, choices=STATUS, default="PENDING", db_index=True)
    submitted_at = models.DateTimeField(default=timezone.now, db_index=True)
    submitted_ip = models.GenericIPAddressField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="+")
    decline_reason = models.TextField(blank=True)
    created_user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                        related_name="registration_request")

    class Meta:
        ordering = ["-submitted_at"]
        constraints = [
            models.UniqueConstraint(fields=["email"], condition=Q(status="PENDING"),
                                    name="one_pending_request_per_email"),
        ]

    def __str__(self):
        return f"{self.email} ({self.status})"


class StaffDocument(models.Model):
    """A licence, certificate or other file held for a staff member. Files are served only through the app."""
    KIND = [("LICENCE", "Professional licence"), ("CERTIFICATE", "Certificate"), ("OTHER", "Other")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    staff = models.ForeignKey(StaffMember, on_delete=models.PROTECT, related_name="documents")
    kind = models.CharField(max_length=20, choices=KIND, default="OTHER")
    title = models.CharField(max_length=150)
    file = models.FileField(upload_to="staff_docs/%Y/%m/")
    expires_on = models.DateField(null=True, blank=True, db_index=True)
    uploaded_at = models.DateTimeField(default=timezone.now)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="+")

    class Meta:
        ordering = ["expires_on", "-uploaded_at"]

