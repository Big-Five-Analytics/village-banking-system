"""Group chat (SRS 5.8, SDD 13). REST and WebSocket both call these functions, so rules are enforced once.

Message lifecycle: validate the sender's *current* membership -> store -> after commit, publish to the
group's channel. Clients that were offline read the history when they reconnect.
"""

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit.services import record
from apps.common.exceptions import Conflict, DomainError, Forbidden, NotFound
from apps.common.realtime import chat_channel, publish
from apps.groups.models import Group, GroupMembership
from apps.groups.permissions import Perm, permissions_for
from apps.notifications import events
from apps.notifications.models import Category
from apps.notifications.services import mark_read as mark_notifications_read

from .models import ChatReadState, GroupConversation, GroupMessage, MessageReport, ModerationAction

HIDDEN_PLACEHOLDER = "This message was hidden by a group moderator."


def conversation_for(group) -> GroupConversation:
    conversation, _ = GroupConversation.objects.get_or_create(group=group)
    return conversation


def active_membership(user, group_id) -> GroupMembership:
    """Chat access follows *current* group membership (FR-CHAT-006); re-checked on every action."""
    membership = (
        GroupMembership.objects.select_related("group", "user")
        .filter(user=user, group_id=group_id, status=GroupMembership.Status.ACTIVE)
        .first()
    )
    if membership is None:
        raise NotFound("Group")
    return membership


def message_data(message: GroupMessage, *, viewer_can_moderate: bool = False) -> dict:
    hidden = message.moderation_status == GroupMessage.Moderation.HIDDEN
    sender = message.sender_membership
    return {
        "id": str(message.id),
        "kind": message.kind,
        "sender_membership_id": str(sender.id),
        "sender_name": sender.user.full_name,
        "content": HIDDEN_PLACEHOLDER if hidden and not viewer_can_moderate else message.content,
        "hidden": hidden,
        "reply_to": str(message.reply_to_id) if message.reply_to_id else None,
        "client_id": message.client_id or None,
        "created_at": message.created_at,
    }


def _clean_content(content: str) -> str:
    content = (content or "").strip()
    if not content:
        raise DomainError("EMPTY_MESSAGE", "Type a message first")
    if len(content) > settings.CHAT_MESSAGE_MAX_LENGTH:
        raise DomainError("MESSAGE_TOO_LONG", f"Messages can be at most {settings.CHAT_MESSAGE_MAX_LENGTH} characters")
    return content


def post_message(membership: GroupMembership, content: str, *, client_id: str = "", kind: str = GroupMessage.Kind.MESSAGE,
                 reply_to_id=None, request=None) -> tuple[GroupMessage, bool]:
    """Returns (message, created). A repeated client_id returns the original message (created=False)."""
    content = _clean_content(content)
    client_id = (client_id or "").strip()[:64]
    group = membership.group
    if group.status != Group.Status.ACTIVE:
        raise DomainError("GROUP_NOT_ACTIVE", f"This group is {group.status}; the chat is read-only", status=403)
    if kind == GroupMessage.Kind.ANNOUNCEMENT and Perm.POST_ANNOUNCEMENTS not in permissions_for(membership):
        raise Forbidden("Only committee members can post announcements")
    if client_id:
        existing = GroupMessage.objects.filter(sender_membership=membership, client_id=client_id).first()
        if existing:
            return existing, False
    conversation = conversation_for(group)
    reply_to = None
    if reply_to_id:
        reply_to = GroupMessage.objects.filter(pk=reply_to_id, conversation=conversation).first()
        if reply_to is None:
            raise DomainError("INVALID_REPLY", "The message you are replying to is not in this group")
    try:
        with transaction.atomic():
            message = GroupMessage.objects.create(
                conversation=conversation, group=group, sender_membership=membership, kind=kind,
                content=content, client_id=client_id, reply_to=reply_to,
            )
            _set_read(conversation, membership, message.created_at)
            if kind == GroupMessage.Kind.ANNOUNCEMENT:
                record(membership.user, "chat.announcement_posted", message, group=group, request=request)
                events.announcement_posted(message)
            else:
                events.chat_message_posted(message)
            publish(chat_channel(group.pk), "chat.event", {"type": "message.created", "message": message_data(message)})
    except IntegrityError:
        # Two copies of the same send raced each other; the first one won.
        return GroupMessage.objects.get(sender_membership=membership, client_id=client_id), False
    return message, True


def history(membership: GroupMembership, *, before=None, after=None, limit=None) -> dict:
    conversation = conversation_for(membership.group)
    limit = max(1, min(int(limit or settings.CHAT_HISTORY_PAGE_SIZE), 200))
    can_moderate = Perm.MODERATE_CHAT in permissions_for(membership)
    qs = GroupMessage.objects.filter(conversation=conversation).select_related("sender_membership__user")

    def anchor(message_id):
        msg = GroupMessage.objects.filter(pk=message_id, conversation=conversation).first()
        if msg is None:
            raise DomainError("INVALID_CURSOR", "Unknown message id")
        return msg

    if after:
        # Catch-up after a reconnect: everything newer than the last message the device saw.
        a = anchor(after)
        page = list(qs.filter(created_at__gte=a.created_at).exclude(pk=a.pk).order_by("created_at", "id")[: limit + 1])
        has_more = len(page) > limit
        page = page[:limit]
    else:
        if before:
            b = anchor(before)
            qs = qs.filter(created_at__lte=b.created_at).exclude(pk=b.pk)
        page = list(qs.order_by("-created_at", "-id")[: limit + 1])
        has_more = len(page) > limit
        page = list(reversed(page[:limit]))
    state = ChatReadState.objects.filter(conversation=conversation, membership=membership).first()
    return {
        "messages": [message_data(m, viewer_can_moderate=can_moderate) for m in page],
        "has_more": has_more,
        "last_read_at": state.last_read_at if state else None,
        "unread_count": unread_count(membership),
    }


def _set_read(conversation, membership, at) -> None:
    state, created = ChatReadState.objects.get_or_create(
        conversation=conversation, membership=membership, defaults={"last_read_at": at}
    )
    if not created and at > state.last_read_at:
        state.last_read_at = at
        state.save(update_fields=["last_read_at"])


def unread_count(membership: GroupMembership) -> int:
    conversation = conversation_for(membership.group)
    state = ChatReadState.objects.filter(conversation=conversation, membership=membership).first()
    qs = GroupMessage.objects.filter(conversation=conversation, moderation_status=GroupMessage.Moderation.VISIBLE).exclude(
        sender_membership=membership
    )
    if state:
        qs = qs.filter(created_at__gt=state.last_read_at)
    else:
        qs = qs.filter(created_at__gte=membership.joined_at)
    return qs.count()


@transaction.atomic
def mark_read(membership: GroupMembership, message_id) -> int:
    conversation = conversation_for(membership.group)
    message = GroupMessage.objects.filter(pk=message_id, conversation=conversation).first()
    if message is None:
        raise NotFound("Message")
    _set_read(conversation, membership, message.created_at)
    if unread_count(membership) == 0:
        mark_notifications_read(membership.user, group=membership.group, category=Category.CHAT)
    return unread_count(membership)


# --- Reporting and moderation ---------------------------------------------------------------------

def _get_message(group, message_id) -> GroupMessage:
    message = (
        GroupMessage.objects.select_for_update()
        .select_related("sender_membership__user", "group")
        .filter(group=group, pk=message_id)
        .first()
    )
    if message is None:
        raise NotFound("Message")
    return message


@transaction.atomic
def report_message(membership, message_id, *, reason: str, details: str = "", request=None) -> MessageReport:
    message = _get_message(membership.group, message_id)
    if message.sender_membership_id == membership.pk:
        raise DomainError("OWN_MESSAGE", "You cannot report your own message")
    if MessageReport.objects.filter(message=message, reporter=membership).exists():
        raise Conflict("ALREADY_REPORTED", "You have already reported this message")
    report = MessageReport.objects.create(message=message, reporter=membership, reason=reason, details=details)
    record(membership.user, "chat.message_reported", report, group=membership.group, request=request, reason=reason)
    events.message_reported(report)
    return report


def _require_reason(reason: str) -> str:
    if not (reason or "").strip():
        raise DomainError("REASON_REQUIRED", "Record a reason for this moderation decision")
    return reason.strip()


@transaction.atomic
def hide_message(moderator_membership, message_id, *, reason: str, request=None) -> GroupMessage:
    reason = _require_reason(reason)
    message = _get_message(moderator_membership.group, message_id)
    if message.moderation_status == GroupMessage.Moderation.HIDDEN:
        raise Conflict("ALREADY_HIDDEN", "This message is already hidden")
    message.moderation_status = GroupMessage.Moderation.HIDDEN
    message.save(update_fields=["moderation_status"])
    open_reports = list(message.reports.filter(status=MessageReport.Status.OPEN))
    ModerationAction.objects.create(
        message=message, report=open_reports[0] if open_reports else None, moderator=moderator_membership.user,
        action=ModerationAction.Action.HIDE, reason=reason,
    )
    message.reports.filter(status=MessageReport.Status.OPEN).update(
        status=MessageReport.Status.ACTIONED, resolved_by=moderator_membership.user, resolved_at=timezone.now()
    )
    record(moderator_membership.user, "chat.message_hidden", message, group=message.group, reason=reason, request=request)
    publish(chat_channel(message.group_id), "chat.event", {"type": "message.hidden", "message_id": str(message.id)})
    return message


@transaction.atomic
def restore_message(moderator_membership, message_id, *, reason: str, request=None) -> GroupMessage:
    reason = _require_reason(reason)
    message = _get_message(moderator_membership.group, message_id)
    if message.moderation_status != GroupMessage.Moderation.HIDDEN:
        raise Conflict("NOT_HIDDEN", "This message is not hidden")
    message.moderation_status = GroupMessage.Moderation.VISIBLE
    message.save(update_fields=["moderation_status"])
    ModerationAction.objects.create(
        message=message, moderator=moderator_membership.user, action=ModerationAction.Action.RESTORE, reason=reason
    )
    record(moderator_membership.user, "chat.message_restored", message, group=message.group, reason=reason, request=request)
    publish(chat_channel(message.group_id), "chat.event", {"type": "message.restored", "message": message_data(message)})
    return message


@transaction.atomic
def dismiss_report(moderator_membership, report_id, *, reason: str, request=None) -> MessageReport:
    reason = _require_reason(reason)
    report = (
        MessageReport.objects.select_for_update()
        .filter(pk=report_id, message__group=moderator_membership.group)
        .first()
    )
    if report is None:
        raise NotFound("Report")
    if report.status != MessageReport.Status.OPEN:
        raise Conflict("REPORT_CLOSED", f"This report is already {report.status}")
    report.status = MessageReport.Status.DISMISSED
    report.resolved_by = moderator_membership.user
    report.resolved_at = timezone.now()
    report.save(update_fields=["status", "resolved_by", "resolved_at"])
    ModerationAction.objects.create(
        message=report.message, report=report, moderator=moderator_membership.user,
        action=ModerationAction.Action.DISMISS_REPORT, reason=reason,
    )
    record(moderator_membership.user, "chat.report_dismissed", report, group=moderator_membership.group,
           reason=reason, request=request)
    return report
