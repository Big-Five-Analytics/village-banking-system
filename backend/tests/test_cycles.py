"""Rule versions, cycles, periods, declarations and contribution obligations."""

from decimal import Decimal

from django.utils import timezone

from apps.cycles.models import DeclarationRevision
from conftest import trial_balance


def test_rotating_cycles_are_not_offered_yet(world):
    # The rule version is valid, but starting a rotating cycle is refused.
    draft = world.c("alice").post(world.url("rules/"), {"model_type": "rotating"}, format="json").data
    world.c("alice").post(world.url(f"rules/{draft['id']}/publish/"))
    r = world.c("alice").post(world.url("cycles/"), {"name": "Rotating", "start_date": str(timezone.localdate())}, format="json")
    assert r.data["error"]["code"] == "MODEL_NOT_SUPPORTED"


def test_published_rules_cannot_be_changed(world):
    version = world.cycle.rule_version
    r = world.c("alice").patch(world.url(f"rules/{version.id}/"), {"interest_rate_percent": "20"}, format="json")
    assert r.status_code == 409
    assert r.data["error"]["code"] == "RULES_PUBLISHED"


def test_a_rule_change_creates_a_new_version_and_running_cycles_keep_theirs(world):
    r = world.c("alice").post(world.url("rules/"), {"interest_rate_percent": "20"}, format="json")
    assert r.status_code == 201
    assert r.data["version_number"] == 2
    world.c("alice").post(world.url(f"rules/{r.data['id']}/publish/"))
    world.cycle.refresh_from_db()
    assert Decimal(world.cycle.config["interest_rate_percent"]) == Decimal("10")


def test_invalid_rules_are_refused(world):
    r = world.c("alice").post(world.url("rules/"), {"savings_policy": "fixed", "savings_amount": "0"}, format="json")
    assert r.status_code == 400
    assert "savings_amount" in r.data["error"]["details"]["fields"]


def test_only_administrators_edit_rules(world):
    assert world.c("bob").post(world.url("rules/"), {}, format="json").status_code == 403


def test_cycle_has_six_monthly_periods(world):
    periods = world.c("carol").get(world.curl()).data["periods"]
    assert [p["number"] for p in periods] == [1, 2, 3, 4, 5, 6]
    assert periods[0]["start_date"] == str(world.cycle.start_date)


def test_fixed_savings_create_obligations_on_activation(make_world):
    world = make_world({"savings_policy": "fixed", "savings_amount": "200"})
    rows = world.c("carol").get(world.curl("obligations/")).data
    assert len(rows) == 6
    assert {r["amount_due"] for r in rows} == {Decimal("200.00")}
    assert rows[0]["status"] == "pending"


def test_declaration_sets_variable_savings_and_keeps_revisions(world):
    period = world.period(1)
    url = world.curl(f"periods/{period.id}/declaration/")
    r = world.c("carol").put(url, {"declared_savings": "300", "requested_borrowing": "500"}, format="json")
    assert r.status_code == 200, r.data
    r = world.c("carol").put(url, {"declared_savings": "350"}, format="json")
    assert r.data["revision"] == 2
    assert DeclarationRevision.objects.filter(declaration_id=r.data["id"]).count() == 2
    assert world.obligation("carol").amount_due == Decimal("350.00")
    # A declaration is an intention, not money: nothing reaches the ledger (BR-009).
    assert all(v == 0 for v in trial_balance(world).values())


def test_minimum_policy_never_lowers_what_is_due(make_world):
    world = make_world({"savings_policy": "minimum", "savings_amount": "100"})
    url = world.curl(f"periods/{world.period(1).id}/declaration/")
    world.c("carol").put(url, {"declared_savings": "50"}, format="json")
    assert world.obligation("carol").amount_due == Decimal("100.00")


def test_officers_see_all_declarations_members_do_not(world):
    period = world.period(1)
    world.c("carol").put(world.curl(f"periods/{period.id}/declaration/"), {"declared_savings": "300"}, format="json")
    assert world.c("dan").get(world.curl(f"periods/{period.id}/declarations/")).data["totals"]["declared_savings"] == Decimal("300.00")
    assert world.c("carol").get(world.curl(f"periods/{period.id}/declarations/")).status_code == 403


def test_cycle_cannot_be_activated_twice_or_alongside_another(world):
    r = world.c("alice").post(world.curl("activate/"))
    assert r.data["error"]["code"] == "CYCLE_NOT_DRAFT"
    second = world.c("alice").post(world.url("cycles/"), {"name": "Next", "start_date": str(timezone.localdate())}, format="json")
    world.c("alice").post(world.url(f"cycles/{second.data['id']}/accept-rules/"), {"accept": True}, format="json")
    r = world.c("alice").post(world.url(f"cycles/{second.data['id']}/activate/"))
    assert r.data["error"]["code"] == "CYCLE_ALREADY_RUNNING"
