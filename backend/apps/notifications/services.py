"""In-app notifications created from committed domain events (SDD 13.4).

`notify` runs inside the business transaction, so a notification exists only if the event committed.
Pushing it to open WebSockets and sending optional SMS happen after commit; their failure is recorded
and never undoes the event.
"""

import logging

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts import sms
from apps.common.realtime import publish, user_channel

from .models import IN_APP_ONLY, MANDATORY_CATEGORIES, Category, Notification, NotificationDelivery, NotificationPreference

log = logging.getLogger(__name__)


def preferences_for(user) -> dict[str, dict]:
    stored = {p.category: p for p in NotificationPreference.objects.filter(user=user)}
    result = {}
    for category in Category.values:
        p = stored.get(category)
        mandatory = category in MANDATORY_CATEGORIES
        result[category] = {
            "category": category,
            "mandatory": mandatory,
            "in_app": True if mandatory else (p.in_app if p else True),
            "sms": False if category in IN_APP_ONLY else (p.sms if p else False),
            "sms_available": category not in IN_APP_ONLY,
        }
    return result


def unread_count(user) -> int:
    return Notification.objects.filter(user=user, read_at__isnull=True).count()


def serialize(n: Notification) -> dict:
    return {
        "id": str(n.id),
        "group_id": str(n.group_id) if n.group_id else None,
        "category": n.category,
        "event_type": n.event_type,
        "title": n.title,
        "body": n.body,
        "entity_type": n.entity_type,
        "entity_id": n.entity_id,
        "data": n.data,
        "read": n.read_at is not None,
        "created_at": n.created_at,
        "updated_at": n.updated_at,
    }


def push(n: Notification) -> None:
    publish(user_channel(n.user_id), "notification.event", {
        "type": "notification", "notification": serialize(n), "unread_count": unread_count(n.user),
    })


def _deliver_sms(delivery_id) -> None:
    delivery = NotificationDelivery.objects.select_related("notification__user").get(pk=delivery_id)
    n = delivery.notification
    delivery.attempts += 1
    try:
        sms.send_sms(n.user.phone, f"VillageCycle: {n.title}. {n.body}"[:300])
        delivery.status, delivery.sent_at = NotificationDelivery.Status.SENT, timezone.now()
    except Exception as exc:  # noqa: BLE001 - provider outage must not surface to the user's action
        delivery.status, delivery.last_error = NotificationDelivery.Status.FAILED, str(exc)[:300]
        log.warning("SMS notification %s failed", delivery_id, exc_info=True)
    delivery.save(update_fields=["attempts", "status", "sent_at", "last_error"])


def notify(users, *, category: str, event_type: str, title: str, body: str = "", group=None, entity=None,
           data: dict | None = None, dedupe_key: str | None = None) -> list[Notification]:
    """Create one notification per distinct user, honouring their preferences."""
    created = []
    seen = set()
    for user in users:
        if user is None or user.pk in seen or not user.is_active:
            continue
        seen.add(user.pk)
        prefs = preferences_for(user)[category]
        if not prefs["in_app"]:
            continue
        key = f"{dedupe_key}:{user.pk}" if dedupe_key else None
        try:
            with transaction.atomic():
                n = Notification.objects.create(
                    user=user, group=group, category=category, event_type=event_type,
                    title=title[:160], body=body[:500],
                    entity_type=type(entity).__name__ if entity is not None else "",
                    entity_id=str(entity.pk) if entity is not None else "",
                    data=data or {}, dedupe_key=key,
                )
        except IntegrityError:
            continue  # already sent: reminders are idempotent
        push(n)
        if prefs["sms"]:
            delivery = NotificationDelivery.objects.create(notification=n, channel="sms")
            transaction.on_commit(lambda d=delivery.pk: _deliver_sms(d))
        created.append(n)
    return created


def mark_read(user, *, ids=None, group=None, category=None) -> int:
    qs = Notification.objects.filter(user=user, read_at__isnull=True)
    if ids is not None:
        qs = qs.filter(pk__in=ids)
    if group is not None:
        qs = qs.filter(group=group)
    if category is not None:
        qs = qs.filter(category=category)
    count = qs.update(read_at=timezone.now())
    if count:
        publish(user_channel(user.pk), "notification.event", {"type": "unread_count", "unread_count": unread_count(user)})
    return count
