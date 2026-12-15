from django.urls import path

from apps.chat.consumers import GroupChatConsumer
from apps.notifications.consumers import NotificationConsumer

websocket_urlpatterns = [
    path("ws/groups/<uuid:group_id>/chat/", GroupChatConsumer.as_asgi()),
    path("ws/notifications/", NotificationConsumer.as_asgi()),
]
