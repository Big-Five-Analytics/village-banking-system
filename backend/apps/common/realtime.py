"""Publish real-time events to WebSocket clients after the database commit (SDD 13.2 step 4).

Delivery is best effort: if the channel layer (Redis) is down, the record is already committed and clients
catch up from history when they reconnect. A broadcast failure never undoes or fails a business action.
"""

import json
import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction

log = logging.getLogger(__name__)


def chat_channel(group_id) -> str:
    return f"chat.{group_id}"


def user_channel(user_id) -> str:
    return f"user.{user_id}"


def revoke_channel(group_id, user_id) -> str:
    return f"revoke.{group_id}.{user_id}"


def _send(channel_group: str, message: dict) -> None:
    try:
        layer = get_channel_layer()
        if layer is not None:
            async_to_sync(layer.group_send)(channel_group, message)
    except Exception:  # noqa: BLE001 - delivery must never break the committed action
        log.warning("Real-time delivery to %s failed", channel_group, exc_info=True)


def publish(channel_group: str, handler: str, payload: dict) -> None:
    """Queue `payload` for consumers in `channel_group`; `handler` names the consumer method (dots allowed)."""
    from apps.common.renderers import MoneyJSONEncoder

    message = {"type": handler, "payload": json.loads(json.dumps(payload, cls=MoneyJSONEncoder))}
    transaction.on_commit(lambda: _send(channel_group, message))
