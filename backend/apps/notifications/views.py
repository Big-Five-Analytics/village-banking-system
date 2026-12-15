from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.exceptions import DomainError

from . import services
from .models import MANDATORY_CATEGORIES, Category, Notification, NotificationPreference


class NotificationListView(APIView):
    def get(self, request):
        qs = Notification.objects.filter(user=request.user).order_by("-updated_at")
        if request.query_params.get("unread") == "true":
            qs = qs.filter(read_at__isnull=True)
        if group := request.query_params.get("group"):
            qs = qs.filter(group_id=group)
        limit = min(int(request.query_params.get("limit", 50)), 200)
        return Response({
            "unread_count": services.unread_count(request.user),
            "notifications": [services.serialize(n) for n in qs[:limit]],
        })


class UnreadCountView(APIView):
    def get(self, request):
        return Response({"unread_count": services.unread_count(request.user)})


class MarkReadView(APIView):
    class Input(serializers.Serializer):
        ids = serializers.ListField(child=serializers.UUIDField(), required=False)
        all = serializers.BooleanField(required=False, default=False)

    def post(self, request):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        ids = data.validated_data.get("ids")
        if ids is None and not data.validated_data["all"]:
            raise DomainError("NOTHING_SELECTED", "Send the notification ids to mark, or all=true")
        services.mark_read(request.user, ids=None if data.validated_data["all"] else ids)
        return Response({"unread_count": services.unread_count(request.user)})


class PreferencesView(APIView):
    class Item(serializers.Serializer):
        category = serializers.ChoiceField(choices=Category.choices)
        in_app = serializers.BooleanField(required=False)
        sms = serializers.BooleanField(required=False)

    def get(self, request):
        return Response(list(services.preferences_for(request.user).values()))

    def put(self, request):
        data = self.Item(data=request.data, many=True)
        data.is_valid(raise_exception=True)
        current = services.preferences_for(request.user)
        for item in data.validated_data:
            category = item["category"]
            if item.get("in_app") is False and category in MANDATORY_CATEGORIES:
                raise DomainError(
                    "MANDATORY_NOTIFICATION",
                    f"{category.title()} notices are service messages about your money or membership and cannot be turned off",
                )
            if item.get("sms") and not current[category]["sms_available"]:
                raise DomainError("SMS_NOT_AVAILABLE", f"{category.title()} notifications are only shown in the app")
            NotificationPreference.objects.update_or_create(
                user=request.user, category=category,
                defaults={
                    "in_app": item.get("in_app", current[category]["in_app"]),
                    "sms": item.get("sms", current[category]["sms"]),
                },
            )
        return Response(list(services.preferences_for(request.user).values()))
