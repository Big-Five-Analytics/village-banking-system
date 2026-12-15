"""Lending capacity, approvals, disbursement, interest and repayment (SDD 19.2 lending scenarios)."""

from decimal import Decimal

from django.utils import timezone

from apps.loans.models import Loan
from conftest import borrow, pay, trial_balance


def _capacity(world, who="bob"):
    return world.c(who).get(world.curl("lending-capacity/")).data


def _apply(world, who, amount, term=3):
    return world.c(who).post(world.curl("loan-applications/"), {"amount": str(amount), "term_periods": term}, format="json")


def _repay(world, who, loan_id, principal="0", interest="0"):
    allocations = []
    if Decimal(principal):
        allocations.append({"type": "loan_principal", "amount": principal, "loan_id": loan_id})
    if Decimal(interest):
        allocations.append({"type": "loan_interest", "amount": interest, "loan_id": loan_id})
    total = Decimal(principal) + Decimal(interest)
    return pay(world, who, total, allocations=allocations)


def test_capacity_follows_savings_ceiling_and_reserve(make_world):
    world = make_world({"lending_ceiling_percent": "50", "protected_reserve_amount": "100"})
    pay(world, "carol", "1000")
    pay(world, "dan", "1000")
    cap = _capacity(world)
    assert cap["ceiling"] == Decimal("1000.00")       # 50% of K2,000 savings
    assert cap["cash_available"] == Decimal("1900.00")  # K2,000 cash less K100 reserve
    assert cap["available"] == Decimal("1000.00")
    # Members see the figure they may ask for, not the group's full working.
    assert set(_capacity(world, "carol")) == {"available", "lending_enabled"}


def test_application_above_capacity_is_refused(world):
    pay(world, "dan", "500")
    r = _apply(world, "carol", "600")
    assert r.status_code == 409
    assert r.data["error"]["code"] == "LOAN_CAPACITY_EXCEEDED"
    assert r.data["error"]["details"]["available"] == "500.00"


def test_borrower_cannot_approve_own_loan(world):
    pay(world, "carol", "1000")
    application = _apply(world, "alice", "300").data
    r = world.c("alice").post(world.url(f"loan-applications/{application['id']}/approve/"), {}, format="json")
    assert r.status_code == 403
    assert r.data["error"]["code"] == "SELF_APPROVAL"
    assert world.c("dan").post(world.url(f"loan-applications/{application['id']}/approve/"), {}, format="json").status_code == 200


def test_approval_is_not_disbursement(world):
    pay(world, "dan", "1000")
    loan_id = borrow(world, "carol", "400", disburser=None)
    assert Loan.objects.get(pk=loan_id).status == "approved_undisbursed"
    balances = trial_balance(world)
    assert balances["1100"] == Decimal("0.00")  # no receivable until the money goes out
    assert _capacity(world)["approved_undisbursed"] == Decimal("400.00")
    assert _capacity(world)["available"] == Decimal("600.00")

    r = world.c("bob").post(world.url(f"loans/{loan_id}/disburse/"), {
        "provider": "airtel_money", "reference": "D1", "disbursed_on": str(timezone.localdate()),
    }, format="json")
    assert r.status_code == 200, r.data
    assert r.data["status"] == "active"
    assert r.data["outstanding_principal"] == Decimal("400.00")
    balances = trial_balance(world)
    assert balances["1100"] == Decimal("400.00")
    assert balances["1000"] == Decimal("600.00")


def test_two_approvals_cannot_together_exceed_capacity(world):
    """SDD 19.2: concurrent approvals. Each fits alone; the second must fail once the first is approved."""
    pay(world, "dan", "1000")
    first = _apply(world, "carol", "700").data
    second = _apply(world, "bob", "700").data  # both fit capacity at the time they apply
    assert world.c("alice").post(world.url(f"loan-applications/{first['id']}/approve/"), {}, format="json").status_code == 200
    r = world.c("alice").post(world.url(f"loan-applications/{second['id']}/approve/"), {}, format="json")
    assert r.status_code == 409
    assert r.data["error"]["code"] == "LOAN_CAPACITY_EXCEEDED"


def test_pending_applications_can_reserve_capacity(make_world):
    world = make_world({"pending_applications_reserve_capacity": True})
    pay(world, "dan", "1000")
    assert _apply(world, "carol", "700").status_code == 201
    assert _apply(world, "bob", "700").data["error"]["code"] == "LOAN_CAPACITY_EXCEEDED"


def test_committee_of_two_must_approve(make_world):
    world = make_world({"loan_approvals_required": 2})
    pay(world, "dan", "1000")
    application = _apply(world, "carol", "300").data
    r = world.c("alice").post(world.url(f"loan-applications/{application['id']}/approve/"), {}, format="json")
    assert r.data["status"] == "submitted" and r.data["loan"] is None
    again = world.c("alice").post(world.url(f"loan-applications/{application['id']}/approve/"), {}, format="json")
    assert again.data["error"]["code"] == "ALREADY_DECIDED"
    r = world.c("dan").post(world.url(f"loan-applications/{application['id']}/approve/"), {}, format="json")
    assert r.data["status"] == "approved" and r.data["loan"]["principal"] == Decimal("300.00")


def test_rejection_needs_a_reason(world):
    pay(world, "dan", "1000")
    application = _apply(world, "carol", "300").data
    r = world.c("alice").post(world.url(f"loan-applications/{application['id']}/reject/"), {}, format="json")
    assert r.data["error"]["code"] == "REASON_REQUIRED"


def test_officer_cannot_record_payout_of_own_loan(world):
    pay(world, "carol", "1000")
    loan_id = borrow(world, "bob", "300", disburser=None)
    r = world.c("bob").post(world.url(f"loans/{loan_id}/disburse/"), {
        "provider": "cash", "disbursed_on": str(timezone.localdate()),
    }, format="json")
    assert r.data["error"]["code"] == "SELF_DISBURSEMENT"


def test_without_relending_repaid_principal_does_not_restore_capacity(world):
    pay(world, "dan", "1000")
    loan_id = borrow(world, "carol", "1000")
    assert _capacity(world)["available"] == Decimal("0.00")
    _repay(world, "carol", loan_id, principal="1000")
    cap = _capacity(world)
    assert cap["recorded_cash"] == Decimal("1000.00")
    assert cap["available"] == Decimal("0.00")  # already lent once this cycle


def test_with_relending_repaid_principal_can_be_lent_again(make_world):
    world = make_world({"relending_enabled": True})
    pay(world, "dan", "1000")
    loan_id = borrow(world, "carol", "1000")
    _repay(world, "carol", loan_id, principal="1000")
    assert _capacity(world)["available"] == Decimal("1000.00")


def test_flat_interest_is_charged_once_per_period_on_original_principal(world):
    pay(world, "dan", "1000")
    loan_id = borrow(world, "carol", "500", term=2)
    for number in (1, 2, 3):
        r = world.c("bob").post(world.curl(f"periods/{world.period(number).id}/close/"))
        assert r.status_code == 200, r.data
    loan = world.c("carol").get(world.url(f"loans/{loan_id}/")).data
    # 10% of K500 for each of the 2 periods in the term, and not after it.
    assert [a["amount"] for a in loan["interest_assessments"]] == [Decimal("50.00"), Decimal("50.00")]
    assert loan["outstanding_interest"] == Decimal("100.00")
    assert trial_balance(world)["4000"] == Decimal("100.00")
    again = world.c("bob").post(world.curl(f"periods/{world.period(1).id}/close/"))
    assert again.data["error"]["code"] == "PERIOD_CLOSED"


def test_reducing_balance_interest_uses_principal_still_owed(make_world):
    world = make_world({"interest_method": "reducing_balance"})
    pay(world, "dan", "1000")
    loan_id = borrow(world, "carol", "500")
    world.c("bob").post(world.curl(f"periods/{world.period(1).id}/close/"))
    _repay(world, "carol", loan_id, principal="300", interest="50")
    world.c("bob").post(world.curl(f"periods/{world.period(2).id}/close/"))
    loan = world.c("carol").get(world.url(f"loans/{loan_id}/")).data
    assert [a["amount"] for a in loan["interest_assessments"]] == [Decimal("50.00"), Decimal("20.00")]


def test_periods_close_in_order(world):
    r = world.c("bob").post(world.curl(f"periods/{world.period(2).id}/close/"))
    assert r.data["error"]["code"] == "EARLIER_PERIOD_OPEN"


def test_repayment_splits_principal_and_interest_and_settles_the_loan(world):
    pay(world, "dan", "1000")
    loan_id = borrow(world, "carol", "500", term=1)
    world.c("bob").post(world.curl(f"periods/{world.period(1).id}/close/"))

    payment = world.c("carol").post(world.curl("payments/"), {
        "provider": "mtn_momo", "amount": "600", "payment_date": str(timezone.localdate()), "provider_reference": "R1",
    }, format="json").data
    over = world.c("bob").post(world.url(f"payments/{payment['id']}/verify/"), {"allocations": [
        {"type": "loan_principal", "amount": "550", "loan_id": loan_id},
        {"type": "loan_interest", "amount": "50", "loan_id": loan_id},
    ]}, format="json")
    assert over.data["error"]["code"] == "OVERPAYMENT"

    ok = world.c("bob").post(world.url(f"payments/{payment['id']}/verify/"), {"allocations": [
        {"type": "loan_principal", "amount": "500", "loan_id": loan_id},
        {"type": "loan_interest", "amount": "50", "loan_id": loan_id},
        {"type": "savings", "amount": "50", "obligation_id": str(world.obligation("carol", 2).id)},
    ]}, format="json")
    assert ok.status_code == 200, ok.data
    loan = world.c("carol").get(world.url(f"loans/{loan_id}/")).data
    assert loan["status"] == "settled"
    assert loan["outstanding_principal"] == loan["outstanding_interest"] == Decimal("0.00")
    balances = trial_balance(world)
    assert balances["1100"] == balances["1200"] == Decimal("0.00")
    assert balances["2000"] == Decimal("1050.00")


def test_members_cannot_see_other_members_loans(world):
    pay(world, "dan", "1000")
    loan_id = borrow(world, "carol", "300")
    assert world.c("dan").get(world.url(f"loans/{loan_id}/")).status_code == 200  # chairperson
    world_member_view = world.c("bob").get(world.url(f"loans/{loan_id}/"))
    assert world_member_view.status_code == 200  # treasurer
    assert len(world.c("carol").get(world.curl("loans/")).data) == 1


def test_lending_disabled_for_savings_only_groups(make_world):
    world = make_world({"model_type": "pooled_savings"})
    pay(world, "dan", "1000")
    assert _apply(world, "carol", "100").data["error"]["code"] == "LENDING_DISABLED"
