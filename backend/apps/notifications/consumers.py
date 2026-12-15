from channels.db import database_sync_to_async

from apps.common.consumers import AuthenticatedConsumer

from .services import unread_count


class NotificationConsumer(AuthenticatedConsumer):
    """Live notification badge and list updates for the signed-in user: ws/notifications/."""

    async def connect(self):
        if not await self.authorize():
            return
        await self.accept()
        count = await database_sync_to_async(unread_count)(self.user)
        await self.send_json({"type": "unread_count", "unread_count": count})

    async def receive_json(self, content, **kwargs):
        if content.get("type") == "ping":
            await self.send_json({"type": "pong"})

    async def notification_event(self, event):
        await self.send_json(event["payload"])
