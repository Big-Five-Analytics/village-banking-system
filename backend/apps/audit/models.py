from django.conf import settings
from django.db import models

from apps.common.models import AppendOnlyModel


class AuditLog(AppendOnlyModel):
    """Who did what, to which record, when and why (NFR-009). Append-only."""

    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    group = models.ForeignKey("groups.Group", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    action = models.CharField(max_length=80, db_index=True)
    entity_type = models.CharField(max_length=60)
    entity_id = models.CharField(max_length=64)
    reason = models.CharField(max_length=500, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    request_id = models.CharField(max_length=64, blank=True)

    class Meta:
        indexes = [models.Index(fields=["group", "-created_at"]), models.Index(fields=["entity_type", "entity_id"])]
        ordering = ["-created_at"]
