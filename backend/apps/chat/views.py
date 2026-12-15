"""REST endpoints for chat. They also serve as the polling fallback when WebSockets are unavailable."""

from rest_framework import serializers
from rest_framework.response import Response

from apps.groups.permissions import GroupScopedView, Perm

from . import services
from .models import GroupMessage, MessageReport


class SendInput(serializers.Serializer):
    content = serializers.CharField(trim_whitespace=False, allow_blank=True)
    client_id = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    reply_to = serializers.UUIDField(required=False, allow_null=True)


class ReasonInput(serializers.Serializer):
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class MessagesView(GroupScopedView):
    kind = GroupMessage.Kind.MESSAGE

    def get(self, request, group_id):
        p = request.query_params
        return Response(services.history(self.membership, before=p.get("before"), after=p.get("after"), limit=p.get("limit")))

    def post(self, request, group_id):
        data = SendInput(data=request.data)
        data.is_valid(raise_exception=True)
        message, created = services.post_message(
            self.membership, data.validated_data["content"], client_id=data.validated_data["client_id"],
            kind=self.kind, reply_to_id=data.validated_data.get("reply_to"), request=request,
        )
        body = services.message_data(message, viewer_can_moderate=self.has(Perm.MODERATE_CHAT))
        return Response(body, status=201 if created else 200)


class AnnouncementsView(MessagesView):
    kind = GroupMessage.Kind.ANNOUNCEMENT

    def get(self, request, group_id):
        qs = (
            GroupMessage.objects.filter(group=self.group, kind=GroupMessage.Kind.ANNOUNCEMENT,
                                        moderation_status=GroupMessage.Moderation.VISIBLE)
            .select_related("sender_membership__user")
            .order_by("-created_at")[:50]
        )
        return Response([services.message_data(m) for m in qs])


class MarkReadView(GroupScopedView):
    class Input(serializers.Serializer):
        message_id = serializers.UUIDField()

    def post(self, request, group_id):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        return Response({"unread_count": services.mark_read(self.membership, data.validated_data["message_id"])})


class ReportMessageView(GroupScopedView):
    class Input(serializers.Serializer):
        reason = serializers.ChoiceField(choices=MessageReport.Reason.choices)
        details = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")

    def post(self, request, group_id, message_id):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        report = services.report_message(self.membership, message_id, request=request, **data.validated_data)
        return Response({"id": str(report.id), "status": report.status}, status=201)


class ModerateMessageView(GroupScopedView):
    action = ""

    def post(self, request, group_id, message_id):
        self.require(Perm.MODERATE_CHAT)
        data = ReasonInput(data=request.data)
        data.is_valid(raise_exception=True)
        fn = services.hide_message if self.action == "hide" else services.restore_message
        message = fn(self.membership, message_id, reason=data.validated_data["reason"], request=request)
        return Response(services.message_data(message, viewer_can_moderate=True))


class ReportListView(GroupScopedView):
    def get(self, request, group_id):
        self.require(Perm.MODERATE_CHAT)
        status = request.query_params.get("status", MessageReport.Status.OPEN)
        qs = (
            MessageReport.objects.filter(message__group=self.group, status=status)
            .select_related("message__sender_membership__user", "reporter__user")
            .order_by("created_at")
        )
        return Response([
            {
                "id": str(r.id), "status": r.status, "reason": r.reason, "reason_label": r.get_reason_display(),
                "details": r.details, "reported_by": r.reporter.user.full_name, "created_at": r.created_at,
                "message": services.message_data(r.message, viewer_can_moderate=True),
            }
            for r in qs
        ])


class DismissReportView(GroupScopedView):
    def post(self, request, group_id, report_id):
        self.require(Perm.MODERATE_CHAT)
        data = ReasonInput(data=request.data)
        data.is_valid(raise_exception=True)
        report = services.dismiss_report(self.membership, report_id, reason=data.validated_data["reason"], request=request)
        return Response({"id": str(report.id), "status": report.status})
