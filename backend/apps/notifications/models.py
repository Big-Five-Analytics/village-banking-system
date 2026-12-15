from django.conf import settings
from django.db import models

from apps.common.models import UUIDModel


class Category(models.TextChoices):
    ACCOUNT = "account"
    MEMBERSHIP = "membership"
    CONTRIBUTION = "contribution"
    PAYMENT = "payment"
    LOAN = "loan"
    SHAREOUT = "shareout"
    ANNOUNCEMENT = "announcement"
    MODERATION = "moderation"
    CHAT = "chat"


# Service notices about a member's money, membership or duties cannot be switched off in the app
# (FR-NOT-003). Optional categories can be. Marketing messages are not sent at all.
MANDATORY_CATEGORIES = frozenset({
    Category.ACCOUNT, Category.MEMBERSHIP, Category.CONTRIBUTION, Category.PAYMENT, Category.LOAN,
    Category.SHAREOUT, Category.ANNOUNCEMENT, Category.MODERATION,
})
# Never sent by SMS: too frequent and, for chat, content belongs inside the app.
IN_APP_ONLY = frozenset({Category.CHAT, Category.MODERATION})


class Notification(UUIDModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    group = models.ForeignKey("groups.Group", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    category = models.CharField(max_length=20, choices=Category.choices)
    event_type = models.CharField(max_length=60)
    title = models.CharField(max_length=160)
    body = models.CharField(max_length=500, blank=True)
    entity_type = models.CharField(max_length=40, blank=True)
    entity_id = models.CharField(max_length=64, blank=True)
    data = models.JSONField(default=dict, blank=True)
    # Reminders are sent once per subject and stage; the key makes the scheduled job safe to rerun.
    dedupe_key = models.CharField(max_length=150, null=True, blank=True, unique=True)
    read_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["user", "read_at", "-created_at"])]


class NotificationPreference(UUIDModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notification_preferences")
    category = models.CharField(max_length=20, choices=Category.choices)
    in_app = models.BooleanField(default=True)
    sms = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "category"], name="uniq_notification_pref")]


class NotificationDelivery(UUIDModel):
    """An attempt to deliver a notification outside the app. Failure is recorded, never raised (SDD 16)."""

    class Status(models.TextChoices):
        QUEUED = "queued"
        SENT = "sent"
        FAILED = "failed"

    notification = models.ForeignKey(Notification, on_delete=models.CASCADE, related_name="deliveries")
    channel = models.CharField(max_length=20)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.QUEUED)
    attempts = models.PositiveSmallIntegerField(default=0)
    last_error = models.CharField(max_length=300, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
