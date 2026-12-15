"""Shared WebSocket plumbing: who may connect, and closing sockets when sessions are revoked."""

import json

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from apps.common.realtime import user_channel
from apps.common.renderers import MoneyJSONEncoder

CLOSE_UNAUTHENTICATED = 4401
CLOSE_FORBIDDEN = 4403


@database_sync_to_async
def _may_use_api(user) -> bool:
    from apps.compliance.services import outstanding_documents

    return user.is_authenticated and user.is_active and not outstanding_documents(user)


class AuthenticatedConsumer(AsyncJsonWebsocketConsumer):
    """Accepts only signed-in users who have accepted the current legal documents.

    Every consumer joins the user's personal channel so that "log out everywhere" and password resets
    close open sockets too, not only HTTP sessions.
    """

    user_group: str | None = None

    @classmethod
    async def encode_json(cls, content):
        # Same encoding as the REST API: ISO timestamps, amounts as exact strings.
        return json.dumps(content, cls=MoneyJSONEncoder)

    async def authorize(self) -> bool:
        user = self.scope.get("user")
        if user is None or not user.is_authenticated:
            await self.close(code=CLOSE_UNAUTHENTICATED)
            return False
        if not await _may_use_api(user):
            await self.close(code=CLOSE_FORBIDDEN)
            return False
        self.user = user
        self.user_group = user_channel(user.pk)
        await self.channel_layer.group_add(self.user_group, self.channel_name)
        return True

    async def disconnect(self, code):
        if self.user_group:
            await self.channel_layer.group_discard(self.user_group, self.channel_name)

    async def session_revoked(self, event):
        await self.send_json({"type": "session.revoked"})
        await self.close(code=CLOSE_UNAUTHENTICATED)

    async def notification_event(self, event):
        """Personal notification events reach every socket of the user; subclasses may ignore them."""
