"""WebSocket for one group's chat: ws/groups/{group_id}/chat/

Client -> server:  {"type": "message.send", "content": "...", "client_id": "...", "reply_to": null}
                   {"type": "announcement.send", ...}   {"type": "read", "message_id": "..."}   {"type": "ping"}
Server -> client:  {"type": "ready", "unread_count": n}
                   {"type": "message.created" | "message.hidden" | "message.restored", ...}
                   {"type": "message.ack", "client_id": "...", "message": {...}}
                   {"type": "error", "code": "...", "message": "...", "client_id": "..."}
                   {"type": "access.revoked"} then close 4403, when the membership ends.
"""

from channels.db import database_sync_to_async

from apps.common.consumers import CLOSE_FORBIDDEN, AuthenticatedConsumer
from apps.common.exceptions import DomainError
from apps.common.realtime import chat_channel, revoke_channel

from . import services
from .models import GroupMessage


class GroupChatConsumer(AuthenticatedConsumer):
    chat_group: str | None = None
    revoke_group: str | None = None

    async def connect(self):
        if not await self.authorize():
            return
        self.group_id = self.scope["url_route"]["kwargs"]["group_id"]
        try:
            membership = await database_sync_to_async(services.active_membership)(self.user, self.group_id)
        except DomainError:
            await self.close(code=CLOSE_FORBIDDEN)
            return
        self.chat_group = chat_channel(self.group_id)
        self.revoke_group = revoke_channel(self.group_id, self.user.pk)
        await self.channel_layer.group_add(self.chat_group, self.channel_name)
        await self.channel_layer.group_add(self.revoke_group, self.channel_name)
        await self.accept()
        count = await database_sync_to_async(services.unread_count)(membership)
        await self.send_json({"type": "ready", "unread_count": count})

    async def disconnect(self, code):
        for name in (self.chat_group, self.revoke_group):
            if name:
                await self.channel_layer.group_discard(name, self.channel_name)
        await super().disconnect(code)

    async def receive_json(self, content, **kwargs):
        kind = content.get("type")
        client_id = str(content.get("client_id") or "")[:64]
        try:
            if kind in ("message.send", "announcement.send"):
                message = await self._send(content, client_id, kind)
                await self.send_json({"type": "message.ack", "client_id": client_id or None, "message": message})
            elif kind == "read":
                count = await self._read(content.get("message_id"))
                await self.send_json({"type": "unread_count", "unread_count": count})
            elif kind == "ping":
                await self.send_json({"type": "pong"})
            else:
                await self.send_json({"type": "error", "code": "UNKNOWN_TYPE", "message": f"Unknown type: {kind}"})
        except DomainError as exc:
            await self.send_json({"type": "error", "code": exc.code, "message": exc.message, "client_id": client_id or None})
            if exc.code == "NOT_FOUND" and kind != "read":
                await self.close(code=CLOSE_FORBIDDEN)  # membership ended since connecting

    @database_sync_to_async
    def _send(self, content, client_id, kind):
        # Membership is checked again for every message, not just at connect (FR-CHAT-006).
        membership = services.active_membership(self.user, self.group_id)
        message, _ = services.post_message(
            membership, str(content.get("content", "")), client_id=client_id, reply_to_id=content.get("reply_to"),
            kind=GroupMessage.Kind.ANNOUNCEMENT if kind == "announcement.send" else GroupMessage.Kind.MESSAGE,
        )
        return services.message_data(message)

    @database_sync_to_async
    def _read(self, message_id):
        membership = services.active_membership(self.user, self.group_id)
        return services.mark_read(membership, message_id)

    async def chat_event(self, event):
        await self.send_json(event["payload"])

    async def access_revoked(self, event):
        await self.send_json({"type": "access.revoked"})
        await self.close(code=CLOSE_FORBIDDEN)
