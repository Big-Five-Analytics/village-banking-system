"""Payment submission, verification, rejection, reversal, duplicates, idempotency and evidence."""

from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.ledger.models import JournalEntry
from apps.payments.models import Payment
from conftest import pay, trial_balance


def _submit(world, who="carol", amount="300", reference="MP123456", **extra):
    return world.c(who).post(world.curl("payments/"), {
        "provider": "mtn_momo", "amount": amount, "payment_date": str(timezone.localdate()),
        "provider_reference": reference, **extra,
    }, format="json")


def _savings(world, who, amount):
    return [{"type": "savings", "amount": amount, "obligation_id": str(world.obligation(who).id)}]


def test_submitted_payment_does_not_count_until_verified(world):
    r = _submit(world)
    assert r.status_code == 201
    assert r.data["status"] == "submitted"
    summary = world.c("carol").get(world.curl("my-summary/")).data
    assert summary["verified_savings"] == Decimal("0.00")
    assert summary["pending_payments"] == 1


def test_verification_posts_a_balanced_ledger_entry(world):
    payment_id = pay(world, "carol", "300")
    balances = trial_balance(world)
    assert balances["1000"] == Decimal("300.00")  # recorded cash
    assert balances["2000"] == Decimal("300.00")  # member savings (owed to members)
    assert world.c("carol").get(world.curl("my-summary/")).data["verified_savings"] == Decimal("300.00")
    rows = world.c("carol").get(world.curl("obligations/?mine=true")).data
    assert rows[0]["amount_paid"] == Decimal("300.00")
    assert Payment.objects.get(pk=payment_id).journal_entry is not None


def test_allocations_must_add_up_to_the_payment(world):
    payment_id = _submit(world).data["id"]
    r = world.c("bob").post(world.url(f"payments/{payment_id}/verify/"), {"allocations": _savings(world, "carol", "200")}, format="json")
    assert r.data["error"]["code"] == "ALLOCATION_MISMATCH"


def test_nobody_verifies_their_own_payment(world):
    payment_id = _submit(world, who="bob").data["id"]
    r = world.c("bob").post(world.url(f"payments/{payment_id}/verify/"), {"allocations": _savings(world, "bob", "300")}, format="json")
    assert r.status_code == 403
    assert r.data["error"]["code"] == "SELF_VERIFICATION"


def test_ordinary_members_cannot_verify(world):
    payment_id = _submit(world, who="dan").data["id"]
    r = world.c("carol").post(world.url(f"payments/{payment_id}/verify/"), {"allocations": _savings(world, "dan", "300")}, format="json")
    assert r.status_code == 403


def test_members_see_only_their_own_payments(world):
    _submit(world, who="carol", reference="A1")
    _submit(world, who="dan", reference="A2")
    assert len(world.c("carol").get(world.curl("payments/")).data) == 1
    assert len(world.c("bob").get(world.curl("payments/")).data) == 2


def test_duplicate_transaction_reference_is_refused(world):
    assert _submit(world, reference="mp-123 456").status_code == 201
    r = _submit(world, who="dan", reference="MP123456")
    assert r.status_code == 409
    assert r.data["error"]["code"] == "DUPLICATE_REFERENCE"
    # A different provider may reuse the same reference format.
    assert _submit(world, who="dan", reference="MP123456", provider="airtel_money").status_code == 201


def test_rejection_requires_a_reason_and_frees_the_reference(world):
    payment_id = _submit(world).data["id"]
    r = world.c("bob").post(world.url(f"payments/{payment_id}/reject/"), {"reason": ""}, format="json")
    assert r.status_code == 400
    r = world.c("bob").post(world.url(f"payments/{payment_id}/reject/"), {"reason": "Reference not found in MoMo statement"}, format="json")
    assert r.data["status"] == "rejected"
    assert r.data["rejection_reason"] == "Reference not found in MoMo statement"
    assert _submit(world).status_code == 201  # the member can resubmit with the corrected details


def test_reversal_keeps_the_original_and_restores_balances(world):
    payment_id = pay(world, "carol", "300")
    r = world.c("bob").post(world.url(f"payments/{payment_id}/reverse/"), {"reason": "Entered against the wrong member"}, format="json")
    assert r.status_code == 200, r.data
    assert r.data["status"] == "reversed"
    balances = trial_balance(world)
    assert balances["1000"] == balances["2000"] == Decimal("0.00")
    original = Payment.objects.get(pk=payment_id).journal_entry
    assert JournalEntry.objects.filter(reverses=original).count() == 1
    again = world.c("bob").post(world.url(f"payments/{payment_id}/reverse/"), {"reason": "again"}, format="json")
    assert again.status_code == 409


def test_retrying_with_the_same_idempotency_key_creates_one_payment(world):
    body = {"provider": "cash", "amount": "150", "payment_date": str(timezone.localdate())}
    first = world.c("carol").post(world.curl("payments/"), body, format="json", HTTP_IDEMPOTENCY_KEY="k-1")
    second = world.c("carol").post(world.curl("payments/"), body, format="json", HTTP_IDEMPOTENCY_KEY="k-1")
    assert first.status_code == second.status_code == 201
    assert second["Idempotent-Replay"] == "true"
    assert first.data["id"] == second.data["id"]
    assert Payment.objects.count() == 1
    changed = world.c("carol").post(world.curl("payments/"), {**body, "amount": "999"}, format="json", HTTP_IDEMPOTENCY_KEY="k-1")
    assert changed.data["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"


def test_mobile_money_payments_need_a_reference(world):
    r = _submit(world, reference="")
    assert r.status_code == 400
    assert "provider_reference" in r.data["error"]["details"]["fields"]


def test_evidence_must_be_an_image_or_pdf_and_is_private(make_world):
    world = make_world(members=("carol", "dan", "eve"))
    bad = SimpleUploadedFile("receipt.png", b"MZ not an image", content_type="image/png")
    r = world.c("carol").post(world.curl("payments/"), {
        "provider": "mtn_momo", "amount": "100", "payment_date": str(timezone.localdate()),
        "provider_reference": "EV1", "evidence": bad,
    }, format="multipart")
    assert r.data["error"]["code"] == "EVIDENCE_TYPE"

    png = SimpleUploadedFile("receipt.png", b"\x89PNG\r\n\x1a\n" + b"0" * 64, content_type="image/png")
    r = world.c("carol").post(world.curl("payments/"), {
        "provider": "mtn_momo", "amount": "100", "payment_date": str(timezone.localdate()),
        "provider_reference": "EV2", "evidence": png,
    }, format="multipart")
    assert r.status_code == 201, r.data
    url = world.url(f"payments/{r.data['id']}/evidence/")
    assert world.c("carol").get(url).status_code == 200
    assert world.c("bob").get(url).status_code == 200
    assert world.c("dan").get(url).status_code == 200  # chairperson
    assert world.c("eve").get(url).status_code == 403  # another member's receipt


def test_future_dated_payments_are_refused(world):
    r = world.c("carol").post(world.curl("payments/"), {
        "provider": "cash", "amount": "100", "payment_date": str(timezone.localdate() + timezone.timedelta(days=3)),
    }, format="json")
    assert r.data["error"]["code"] == "FUTURE_DATE"
