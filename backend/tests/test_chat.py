"""Group chat over REST: membership-based access, history, announcements, reporting and moderation."""

from apps.audit.models import AuditLog
from apps.chat.models import GroupMessage, ModerationAction
from apps.notifications.models import Notification
from conftest import client_for, make_user


def _send(world, who, content, **extra):
    return world.c(who).post(world.url("chat/messages/"), {"content": content, **extra}, format="json")


def test_members_send_and_read_messages(world):
    r = _send(world, "carol", "Mwapoleni! Meeting is on Saturday.")
    assert r.status_code == 201, r.data
    assert r.data["sender_name"] == "Carol Mwale"
    history = world.c("dan").get(world.url("chat/messages/")).data
    assert [m["content"] for m in history["messages"]] == ["Mwapoleni! Meeting is on Saturday."]
    assert history["unread_count"] == 1


def test_people_outside_the_group_cannot_read_or_post(world):
    _send(world, "carol", "Private to the group")
    outsider = client_for(make_user("Outsider"))
    assert outsider.get(world.url("chat/messages/")).status_code == 404
    assert outsider.post(world.url("chat/messages/"), {"content": "hi"}, format="json").status_code == 404


def test_empty_and_overlong_messages_are_refused(world):
    assert _send(world, "carol", "   ").data["error"]["code"] == "EMPTY_MESSAGE"
    assert _send(world, "carol", "x" * 2001).data["error"]["code"] == "MESSAGE_TOO_LONG"


def test_resending_with_the_same_client_id_does_not_duplicate(world):
    first = _send(world, "carol", "Hello", client_id="phone-1")
    again = _send(world, "carol", "Hello", client_id="phone-1")
    assert first.status_code == 201 and again.status_code == 200
    assert first.data["id"] == again.data["id"]
    assert GroupMessage.objects.count() == 1


def test_history_pages_backwards_and_catches_up_forwards(world):
    ids = [_send(world, "carol", f"message {i}").data["id"] for i in range(5)]
    latest = world.c("dan").get(world.url("chat/messages/?limit=2")).data
    assert [m["id"] for m in latest["messages"]] == ids[3:]
    assert latest["has_more"]
    older = world.c("dan").get(world.url(f"chat/messages/?limit=2&before={ids[3]}")).data
    assert [m["id"] for m in older["messages"]] == ids[1:3]
    newer = world.c("dan").get(world.url(f"chat/messages/?after={ids[1]}")).data
    assert [m["id"] for m in newer["messages"]] == ids[2:]


def test_replies_must_point_into_the_same_group(world, make_world):
    other = make_world()
    foreign = _send(other, "carol", "elsewhere").data["id"]
    assert _send(world, "carol", "reply", reply_to=foreign).data["error"]["code"] == "INVALID_REPLY"
    own = _send(world, "dan", "question").data["id"]
    assert _send(world, "carol", "answer", reply_to=own).data["reply_to"] == own


def test_only_committee_members_post_announcements(world):
    r = world.c("carol").post(world.url("chat/announcements/"), {"content": "Free money!"}, format="json")
    assert r.status_code == 403
    r = world.c("alice").post(world.url("chat/announcements/"), {"content": "Share-out is on 30 June."}, format="json")
    assert r.status_code == 201 and r.data["kind"] == "announcement"
    assert [a["content"] for a in world.c("carol").get(world.url("chat/announcements/")).data] == ["Share-out is on 30 June."]
    assert Notification.objects.filter(category="announcement").count() == 3  # everyone but the sender
    assert AuditLog.objects.filter(action="chat.announcement_posted").exists()


def test_removed_members_lose_chat_access_but_their_messages_remain(world):
    _send(world, "carol", "I said this while a member")
    carol = world.memberships["carol"]
    world.c("alice").post(world.url(f"members/{carol.id}/remove/"), {"reason": "Left the village"}, format="json")
    assert world.c("carol").get(world.url("chat/messages/")).status_code == 404
    assert _send(world, "carol", "still here?").status_code == 404
    history = world.c("dan").get(world.url("chat/messages/")).data["messages"]
    assert history[0]["sender_name"] == "Carol Mwale"


def test_chat_is_read_only_while_a_group_is_suspended(world):
    world.group.status = "suspended"
    world.group.save()
    # A suspended group's members are not active members of an active group; posting is refused.
    r = _send(world, "carol", "hello")
    assert r.status_code == 403
    assert r.data["error"]["code"] == "GROUP_NOT_ACTIVE"


def test_reporting_and_hiding_a_message(world):
    message_id = _send(world, "carol", "Rude remark").data["id"]
    assert world.c("carol").post(world.url(f"chat/messages/{message_id}/report/"), {"reason": "abuse"}, format="json").data["error"]["code"] == "OWN_MESSAGE"
    r = world.c("bob").post(world.url(f"chat/messages/{message_id}/report/"), {"reason": "abuse", "details": "Insulted a member"}, format="json")
    assert r.status_code == 201
    again = world.c("bob").post(world.url(f"chat/messages/{message_id}/report/"), {"reason": "abuse"}, format="json")
    assert again.data["error"]["code"] == "ALREADY_REPORTED"
    # Moderators (administrator, chairpersons) are told.
    assert set(Notification.objects.filter(category="moderation").values_list("user__full_name", flat=True)) == {"Alice Banda", "Dan Mwale"}

    reports = world.c("alice").get(world.url("chat/reports/")).data
    assert reports[0]["message"]["content"] == "Rude remark"
    assert world.c("carol").get(world.url("chat/reports/")).status_code == 403
    assert world.c("bob").post(world.url(f"chat/messages/{message_id}/hide/"), {"reason": "x"}, format="json").status_code == 403

    no_reason = world.c("alice").post(world.url(f"chat/messages/{message_id}/hide/"), {}, format="json")
    assert no_reason.data["error"]["code"] == "REASON_REQUIRED"
    assert world.c("alice").post(world.url(f"chat/messages/{message_id}/hide/"), {"reason": "Breaks community guidelines"}, format="json").status_code == 200

    member_view = world.c("bob").get(world.url("chat/messages/")).data["messages"][0]
    assert member_view["hidden"] and member_view["content"] != "Rude remark"
    moderator_view = world.c("dan").get(world.url("chat/messages/")).data["messages"][0]
    assert moderator_view["content"] == "Rude remark"  # evidence kept for moderators (SDD 13.3)
    assert world.c("alice").get(world.url("chat/reports/")).data == []  # report closed as actioned

    world.c("alice").post(world.url(f"chat/messages/{message_id}/restore/"), {"reason": "Appeal accepted"}, format="json")
    assert list(ModerationAction.objects.order_by("created_at").values_list("action", "reason")) == [
        ("hide", "Breaks community guidelines"), ("restore", "Appeal accepted"),
    ]
    assert AuditLog.objects.filter(action="chat.message_hidden").exists()


def test_dismissing_a_report_needs_a_reason(world):
    message_id = _send(world, "carol", "Fine message").data["id"]
    report = world.c("bob").post(world.url(f"chat/messages/{message_id}/report/"), {"reason": "spam"}, format="json").data
    r = world.c("alice").post(world.url(f"chat/reports/{report['id']}/dismiss/"), {"reason": ""}, format="json")
    assert r.data["error"]["code"] == "REASON_REQUIRED"
    r = world.c("alice").post(world.url(f"chat/reports/{report['id']}/dismiss/"), {"reason": "Not spam"}, format="json")
    assert r.data["status"] == "dismissed"


def test_chat_notifications_are_grouped_and_never_contain_message_text(world):
    for text in ("secret one", "secret two", "secret three"):
        _send(world, "carol", text)
    notes = Notification.objects.filter(user=world.users["dan"], category="chat")
    assert notes.count() == 1
    note = notes.get()
    assert note.title == "3 new messages in Tiyende Pamodzi"
    assert "secret" not in note.title + note.body
    assert not Notification.objects.filter(user=world.users["carol"], category="chat").exists()


def test_reading_the_chat_clears_unread_counts_and_chat_notifications(world):
    _send(world, "carol", "one")
    last = _send(world, "carol", "two").data["id"]
    assert world.c("dan").get(world.url("chat/messages/")).data["unread_count"] == 2
    r = world.c("dan").post(world.url("chat/read/"), {"message_id": last}, format="json")
    assert r.data["unread_count"] == 0
    assert not Notification.objects.filter(user=world.users["dan"], category="chat", read_at__isnull=True).exists()
