"""Notifications from domain events, preferences, SMS delivery and scheduled reminders."""

from datetime import timedelta

from django.utils import timezone

from apps.accounts import sms
from apps.notifications.models import Notification, NotificationDelivery
from apps.notifications.reminders import send_reminders
from conftest import borrow, client_for, make_user, pay


def _titles(world, who, category=None):
    qs = Notification.objects.filter(user=world.users[who])
    if category:
        qs = qs.filter(category=category)
    return list(qs.order_by("created_at").values_list("title", flat=True))


def test_payment_events_reach_the_treasurer_and_the_payer(world):
    r = world.c("carol").post(world.curl("payments/"), {
        "provider": "mtn_momo", "amount": "300", "payment_date": str(timezone.localdate()), "provider_reference": "N1",
    }, format="json")
    assert _titles(world, "bob", "payment") == ["Payment to verify: K300.00 from Carol Mwale"]
    assert _titles(world, "dan", "payment") == []  # chairpersons don't verify payments
    world.c("bob").post(world.url(f"payments/{r.data['id']}/reject/"), {"reason": "Reference not on statement"}, format="json")
    note = Notification.objects.get(user=world.users["carol"], event_type="payment.rejected")
    assert note.title == "Your payment of K300.00 was not accepted"
    assert note.body == "Reference not on statement"

    pay(world, "carol", "250")
    assert "Your payment of K250.00 was verified" in _titles(world, "carol", "payment")


def test_loan_events(world):
    pay(world, "dan", "1000")
    loan_id = borrow(world, "carol", "400")
    carol = _titles(world, "carol", "loan")
    assert carol[0] == "Your loan of K400.00 was approved"
    assert carol[1].startswith("Loan of K400.00 paid out")
    assert "Loan request: K400.00 from Carol Mwale" in _titles(world, "alice", "loan")
    assert "Loan to pay out: K400.00 to Carol Mwale" in _titles(world, "bob", "loan")
    world.c("bob").post(world.curl(f"periods/{world.period(1).id}/close/"))
    assert _titles(world, "carol", "loan")[-1] == "Interest of K40.00 added to your loan"
    assert loan_id


def test_membership_request_notifications(world):
    code = world.c("alice").post(world.url("invitations/"), {}, format="json").data["code"]
    applicant = make_user("Esther Tembo")
    client = client_for(applicant)
    req = client.post(world.url("membership-requests/submit/"), {"code": code, "accept_conditions": True}, format="json").data
    assert "Esther Tembo asked to join Tiyende Pamodzi" in _titles(world, "alice", "membership")
    world.c("alice").post(world.url(f"membership-requests/{req['id']}/approve/"), {}, format="json")
    titles = client.get("/api/v1/notifications/").data
    assert titles["notifications"][0]["title"] == "Welcome to Tiyende Pamodzi"
    assert titles["unread_count"] == 1


def test_users_see_only_their_own_notifications_and_can_mark_them_read(world):
    pay(world, "carol", "100")
    carol, dan = world.c("carol"), world.c("dan")
    mine = carol.get("/api/v1/notifications/").data
    assert mine["unread_count"] == 1
    assert dan.get("/api/v1/notifications/").data["notifications"] == []
    note_id = mine["notifications"][0]["id"]
    # Marking someone else's notification does nothing.
    dan.post("/api/v1/notifications/read/", {"ids": [note_id]}, format="json")
    assert carol.get("/api/v1/notifications/unread-count/").data["unread_count"] == 1
    assert carol.post("/api/v1/notifications/read/", {"ids": [note_id]}, format="json").data["unread_count"] == 0


def test_mandatory_notices_cannot_be_switched_off_but_chat_can(world):
    client = world.c("dan")
    r = client.put("/api/v1/notifications/preferences/", [{"category": "payment", "in_app": False}], format="json")
    assert r.data["error"]["code"] == "MANDATORY_NOTIFICATION"
    r = client.put("/api/v1/notifications/preferences/", [{"category": "chat", "in_app": False}], format="json")
    assert r.status_code == 200
    prefs = {p["category"]: p for p in r.data}
    assert prefs["chat"]["in_app"] is False and prefs["payment"]["mandatory"] is True
    world.c("carol").post(world.url("chat/messages/"), {"content": "hello"}, format="json")
    assert not Notification.objects.filter(user=world.users["dan"], category="chat").exists()
    assert Notification.objects.filter(user=world.users["alice"], category="chat").exists()


def test_chat_is_never_sent_by_sms(world):
    r = world.c("dan").put("/api/v1/notifications/preferences/", [{"category": "chat", "sms": True}], format="json")
    assert r.data["error"]["code"] == "SMS_NOT_AVAILABLE"


def test_sms_opt_in_delivers_and_records_the_attempt(world, django_capture_on_commit_callbacks):
    world.c("carol").put("/api/v1/notifications/preferences/", [{"category": "payment", "sms": True}], format="json")
    sms.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        pay(world, "carol", "100")
    delivery = NotificationDelivery.objects.get()
    assert delivery.status == "sent"
    assert sms.outbox[-1][1].startswith("VillageCycle: Your payment of K100.00 was verified")


def test_sms_failure_does_not_undo_the_payment(world, django_capture_on_commit_callbacks, monkeypatch):
    world.c("carol").put("/api/v1/notifications/preferences/", [{"category": "payment", "sms": True}], format="json")

    def broken(*args, **kwargs):
        raise ConnectionError("SMS gateway down")

    monkeypatch.setattr(sms, "send_sms", broken)
    with django_capture_on_commit_callbacks(execute=True):
        payment_id = pay(world, "carol", "100")
    delivery = NotificationDelivery.objects.get()
    assert delivery.status == "failed" and "gateway down" in delivery.last_error
    assert world.c("carol").get(world.curl("my-summary/")).data["verified_savings"] == 100
    assert payment_id


def test_share_out_approval_tells_every_member_their_amount(world):
    pay(world, "carol", "1000")
    pay(world, "dan", "500")
    for period in world.cycle.periods.order_by("number"):
        world.c("bob").post(world.curl(f"periods/{period.id}/close/"))
    world.c("alice").post(world.curl("start-closing/"))
    batch = world.c("bob").post(world.curl("shareout/prepare/")).data
    assert "Share-out ready for approval (K1,500.00 to pay out)" in _titles(world, "alice", "shareout")
    world.c("alice").post(world.url(f"shareouts/{batch['id']}/approve/"))
    world.c("dan").post(world.url(f"shareouts/{batch['id']}/approve/"))
    note = Notification.objects.get(user=world.users["carol"], event_type="shareout.approved")
    assert note.body == "You will receive K1,000.00."


def test_reminders_are_sent_once_per_stage(make_world):
    world = make_world({"savings_policy": "fixed", "savings_amount": "200"})
    first = world.period(1)
    today = first.due_date - timedelta(days=1)
    counts = send_reminders(today)
    assert counts["due_soon"] == 4  # every member owes K200 for period 1
    assert counts["declaration"] == 0  # period 1's declaration deadline has passed
    assert send_reminders(today)["due_soon"] == 4  # attempted again...
    assert Notification.objects.filter(event_type="contribution.due_soon").count() == 4  # ...but sent once

    pay(world, "carol", "200")
    send_reminders(first.due_date + timedelta(days=1))
    overdue = set(Notification.objects.filter(event_type="contribution.overdue").values_list("user__full_name", flat=True))
    assert "Carol Mwale" not in overdue and "Dan Mwale" in overdue
    assert _titles(world, "dan", "contribution")[-1] == "Savings of K200.00 is overdue"


def test_declaration_and_loan_due_reminders(world):
    second = world.period(2)
    counts = send_reminders(second.declaration_deadline - timedelta(days=1))
    assert counts["declaration"] == 4
    world.c("carol").put(world.curl(f"periods/{second.id}/declaration/"), {"declared_savings": "100"}, format="json")

    pay(world, "dan", "1000")
    borrow(world, "carol", "300", term=1)
    loan_due = Notification.objects.none()
    from apps.loans.models import Loan

    loan = Loan.objects.get()
    send_reminders(loan.due_date - timedelta(days=2))
    loan_due = Notification.objects.filter(event_type="loan.due_soon", user=world.users["carol"])
    assert loan_due.get().title.startswith("Loan balance of K300.00 due")
