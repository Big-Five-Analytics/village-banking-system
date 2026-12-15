"""A whole cycle end to end: savings, a loan, interest, an expense, share-out, payouts, completion."""

from decimal import Decimal

from django.utils import timezone

from apps.loans.models import Loan
from conftest import borrow, pay, trial_balance


def _close_all_periods(world):
    for period in world.cycle.periods.order_by("number"):
        r = world.c("bob").post(world.curl(f"periods/{period.id}/close/"))
        assert r.status_code == 200, r.data


def _ready_to_share(world):
    """Carol saves K3,000 and borrows K800 for one period. Dan saves K1,000. A K10 expense is paid.

    At 6.25% the interest is K50, leaving a K40 surplus, shared 3:1 by savings.
    """
    pay(world, "carol", "3000")
    pay(world, "dan", "1000")
    borrow(world, "carol", "800", term=1)
    r = world.c("bob").post(world.curl("expenses/"), {
        "amount": "10", "category": "stationery", "description": "Record book", "expense_date": str(timezone.localdate()),
    }, format="json")
    assert r.status_code == 201, r.data
    _close_all_periods(world)
    assert world.c("alice").post(world.curl("start-closing/")).status_code == 200


def test_full_cycle_from_savings_to_completion(make_world):
    world = make_world({"interest_rate_percent": "6.25"})  # K50 interest on K800, as in Appendix C
    _ready_to_share(world)
    prepared = world.c("bob").post(world.curl("shareout/prepare/"))
    assert prepared.status_code == 201, prepared.data
    batch = prepared.data
    assert Decimal(batch["surplus"]) == Decimal("40.00")
    rows = {s["member_name"]: s for s in batch["statements"]}
    carol, dan = rows["Carol Mwale"], rows["Dan Mwale"]
    assert carol["surplus_share"] == Decimal("30.00") and dan["surplus_share"] == Decimal("10.00")
    # Appendix C pattern: savings 3,000 (+30 share) less 50 interest and 800 principal owed.
    assert carol["net_payable"] == Decimal("2180.00")
    assert dan["net_payable"] == Decimal("1010.00")

    # Maker-checker: the treasurer who prepared it cannot approve it.
    r = world.c("bob").post(world.url(f"shareouts/{batch['id']}/approve/"))
    assert r.status_code == 403
    assert world.c("alice").post(world.url(f"shareouts/{batch['id']}/approve/")).data["status"] == "draft"
    assert world.c("dan").post(world.url(f"shareouts/{batch['id']}/approve/")).data["status"] == "approved"

    balances = trial_balance(world)
    assert balances["2000"] == Decimal("0.00")      # savings moved to payable
    assert balances["2100"] == Decimal("3190.00")   # share-out payable
    assert balances["1100"] == balances["1200"] == Decimal("0.00")  # loan cleared by offset
    assert balances["4000"] == balances["5000"] == Decimal("0.00")  # income and expenses closed
    assert Loan.objects.get().status == "settled"

    # Cannot complete until every payout is recorded.
    assert world.c("alice").post(world.curl("complete/")).data["error"]["code"] == "PAYOUTS_OUTSTANDING"
    for s in (carol, dan):
        r = world.c("bob").post(world.url(f"shareout-statements/{s['id']}/payout/"), {
            "provider": "mtn_momo", "reference": f"SO-{s['member_name'][:3]}", "paid_on": str(timezone.localdate()),
        }, format="json")
        assert r.status_code == 201, r.data
    assert world.c("carol").post(world.url(f"shareout-statements/{carol['id']}/confirm/")).status_code == 200
    # Members cannot confirm someone else's payout.
    assert world.c("carol").post(world.url(f"shareout-statements/{dan['id']}/confirm/")).status_code == 403

    balances = trial_balance(world)
    assert balances["1000"] == Decimal("0.00")  # all recorded cash paid out
    assert balances["2100"] == Decimal("0.00")
    r = world.c("alice").post(world.curl("complete/"))
    assert r.status_code == 200 and r.data["status"] == "completed"

    # A member sees only their own statement.
    own = world.c("carol").get(world.curl("shareout/")).data["statements"]
    assert [s["member_name"] for s in own] == ["Carol Mwale"]


def test_share_out_waits_for_pending_work(world):
    pay(world, "carol", "1000")
    world.c("dan").post(world.curl("payments/"), {
        "provider": "cash", "amount": "50", "payment_date": str(timezone.localdate()),
    }, format="json")
    _close_all_periods(world)
    world.c("alice").post(world.curl("start-closing/"))
    r = world.c("bob").post(world.curl("shareout/prepare/"))
    assert r.data["error"]["code"] == "SHAREOUT_NOT_READY"


def test_cycle_cannot_start_closing_with_open_periods(world):
    r = world.c("alice").post(world.curl("start-closing/"))
    assert r.data["error"]["code"] == "PERIODS_OPEN"


def test_changed_figures_make_a_prepared_share_out_stale(world):
    _ready_to_share(world)
    batch = world.c("bob").post(world.curl("shareout/prepare/")).data
    world.c("bob").post(world.curl("expenses/"), {
        "amount": "5", "category": "transport", "description": "Bus fare", "expense_date": str(timezone.localdate()),
    }, format="json")
    r = world.c("alice").post(world.url(f"shareouts/{batch['id']}/approve/"))
    assert r.status_code == 409
    assert r.data["error"]["code"] == "STALE_CALCULATION"

    # Recalculating creates a new version and supersedes the old one.
    fresh = world.c("bob").post(world.curl("shareout/prepare/")).data
    assert fresh["version"] == 2
    assert world.c("alice").post(world.url(f"shareouts/{batch['id']}/approve/")).data["error"]["code"] == "SHAREOUT_NOT_DRAFT"


def test_residual_debt_is_carried_forward(make_world):
    world = make_world({"interest_rate_percent": "0"})
    pay(world, "dan", "3000")
    pay(world, "carol", "500")
    borrow(world, "carol", "2000", term=1)
    _close_all_periods(world)
    world.c("alice").post(world.curl("start-closing/"))
    batch = world.c("bob").post(world.curl("shareout/prepare/")).data
    carol = next(s for s in batch["statements"] if s["member_name"] == "Carol Mwale")
    assert carol["net_payable"] == Decimal("0.00")
    assert carol["residual_principal"] == Decimal("1500.00")
    world.c("alice").post(world.url(f"shareouts/{batch['id']}/approve/"))
    world.c("dan").post(world.url(f"shareouts/{batch['id']}/approve/"))
    loan = Loan.objects.get()
    assert loan.status == "active" and loan.carried_forward
    assert trial_balance(world)["1100"] == Decimal("1500.00")


def test_payments_cannot_be_reversed_after_share_out_approval(world):
    payment_id = pay(world, "carol", "1000")
    _close_all_periods(world)
    world.c("alice").post(world.curl("start-closing/"))
    batch = world.c("bob").post(world.curl("shareout/prepare/")).data
    world.c("alice").post(world.url(f"shareouts/{batch['id']}/approve/"))
    world.c("dan").post(world.url(f"shareouts/{batch['id']}/approve/"))
    r = world.c("bob").post(world.url(f"payments/{payment_id}/reverse/"), {"reason": "mistake"}, format="json")
    assert r.data["error"]["code"] == "SHAREOUT_APPROVED"
