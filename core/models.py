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
    # Tamper evidence: each row's checksum covers its own content and the previous row's checksum.
    prev_checksum = models.CharField(max_length=64, blank=True)
    checksum = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def compute_checksum(self, prev):
        import hashlib
        import json
        payload = json.dumps([
            prev, self.created_at.isoformat(), self.action, self.actor_user_id, self.actor_name,
            self.actor_employee_id, self.actor_role, self.target_type, self.target_id, self.detail,
        ], sort_keys=True, default=str)
        return hashlib.sha256(payload.encode()).hexdigest()

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise RuntimeError("AuditEvent is append-only and cannot be changed.")
        last = AuditEvent.objects.order_by("-created_at").values_list("checksum", flat=True).first()
        self.prev_checksum = last or ""
        self.checksum = self.compute_checksum(self.prev_checksum)
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("AuditEvent is append-only and cannot be deleted.")

    @property
    def description(self):
        """Readable one-line summary of the detail, for the audit table."""
        if not self.detail:
            return self.target_type and f"{self.target_type} {self.target_id}".strip() or self.action
        # The IP address is never shown here. It has its own hidden field (see reveal_ip).
        return "; ".join(f"{str(k).replace('_', ' ')}: {v}" for k, v in self.detail.items() if k != "ip")

    @property
    def has_ip(self):
        return bool(self.detail and self.detail.get("ip"))

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.action} by {self.actor_name or 'system'}"


class MailCredential(models.Model):
    """The one row (pk=1) holding the mail account's app password, encrypted with HCMS_FIELD_KEY."""
    password_enc = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name="+")
