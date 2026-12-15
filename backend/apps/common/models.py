import uuid

from django.conf import settings
from django.db import models


class UUIDModel(models.Model):
    """Non-guessable identifiers for externally referenced records (SRS 7.1)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True


class ImmutableRecordError(Exception):
    pass


class AppendOnlyModel(UUIDModel):
    """Rows that may be created but never updated or deleted by the application.

    Used for journals, approvals, reviews and audit evidence. Corrections are new rows.
    """

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ImmutableRecordError(f"{type(self).__name__} records are append-only")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ImmutableRecordError(f"{type(self).__name__} records cannot be deleted")


MONEY = {"max_digits": 14, "decimal_places": 2}


class IdempotencyRecord(models.Model):
    """Stored result of a retried financial write, keyed by the client's Idempotency-Key header."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    key = models.CharField(max_length=100)
    scope = models.CharField(max_length=200)
    request_hash = models.CharField(max_length=64)
    response_status = models.PositiveSmallIntegerField()
    response_body = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "key", "scope"], name="uniq_idempotency_key")]
