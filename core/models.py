import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class AuditEvent(models.Model):
    """
    Append-only. Every state change writes one row. Rows are never edited or deleted.
    The actor is snapshotted (name, employee ID, role) so later changes do not rewrite history.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    action = models.CharField(max_length=80, db_index=True)
    actor_user_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    actor_name = models.CharField(max_length=200, blank=True)
    actor_employee_id = models.CharField(max_length=50, blank=True)
    actor_role = models.CharField(max_length=40, blank=True)
    target_type = models.CharField(max_length=80, blank=True)
    target_id = models.CharField(max_length=64, blank=True)
    detail = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if self.pk and AuditEvent.objects.filter(pk=self.pk).exists():
            raise RuntimeError("AuditEvent is append-only and cannot be changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("AuditEvent is append-only and cannot be deleted.")

    @property
    def description(self):
        """Readable one-line summary of the detail, for the audit table."""
        if not self.detail:
            return self.target_type and f"{self.target_type} {self.target_id}".strip() or self.action
        return "; ".join(f"{str(k).replace('_', ' ')}: {v}" for k, v in self.detail.items())

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.action} by {self.actor_name or 'system'}"


class MailCredential(models.Model):
    """The one row (pk=1) holding the mail account's app password, encrypted with HCMS_FIELD_KEY."""
    password_enc = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name="+")
