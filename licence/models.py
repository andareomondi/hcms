import uuid

from django.conf import settings
from django.db import models


class InstalledLicence(models.Model):
    """Every licence key ever installed. Rows are never edited or deleted: the newest one is in force."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    token = models.TextField()
    hospital = models.CharField(max_length=200)
    expires = models.DateField()
    installed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    installed_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-installed_at"]

    def __str__(self):
        return f"{self.hospital} until {self.expires}"
