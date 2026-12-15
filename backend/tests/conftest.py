"""Shared fixtures: a savings group with officers and members, built through the service layer."""

from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts import sms
from apps.accounts.models import User
from apps.compliance.models import LegalDocument
from apps.compliance.services import accept_documents, current_required_documents
from apps.cycles import services as cycle_services
from apps.cycles.models import ContributionObligation
from apps.groups import services as group_services
from apps.groups.models import GroupMembership, Role


@pytest.fixture(autouse=True)
def _db(db):
    """Every test gets the database, and the seeded placeholder legal documents."""
    now = timezone.now()
    for doc_type in ("platform_terms", "privacy_notice"):
        LegalDocument.objects.get_or_create(
            doc_type=doc_type, version="0.1-draft",
            defaults={"title": doc_type, "body": "placeholder", "status": "published", "published_at": now},
        )
    sms.outbox.clear()


@pytest.fixture
def api():
    return APIClient()


_counter = {"n": 0}


def make_user(name: str, *, verified: bool = True, accepted: bool = True, password: str = "Sav1ngs-Group!") -> User:
    _counter["n"] += 1
    user = User.objects.create_user(f"+2609700{_counter['n']:05d}", password, name)
    if verified:
        user.phone_verified_at = timezone.now()
        user.save(update_fields=["phone_verified_at"])
    if accepted:
        accept_documents(user, [d.id for d in current_required_documents()])
    return user


def client_for(user: User) -> APIClient:
    client = APIClient()
    client.force_login(user)
    return client


def money_str(value) -> str:
    return str(Decimal(value).quantize(Decimal("0.01")))


@dataclass
class World:
    group: object
    cycle: object
    users: dict
    memberships: dict
    cycle_members: dict
    clients: dict = field(default_factory=dict)

    def c(self, name) -> APIClient:
        if name not in self.clients:
            self.clients[name] = client_for(self.users[name])
        return self.clients[name]

    def url(self, path: str = "") -> str:
        return f"/api/v1/groups/{self.group.id}/{path}"

    def curl(self, path: str = "") -> str:
        return self.url(f"cycles/{self.cycle.id}/{path}")

    def obligation(self, name, period_number=1) -> ContributionObligation:
        return ContributionObligation.objects.get(cycle_member=self.cycle_members[name], period__number=period_number)

    def period(self, number):
        return self.cycle.periods.get(number=number)


def build_world(rules: dict | None = None, *, members=("carol", "dan"), activate=True) -> World:
    """alice: administrator + chairperson; bob: treasurer; dan: second chairperson (committee); carol: member."""
    users = {"alice": make_user("Alice Banda"), "bob": make_user("Bob Phiri")}
    for name in members:
        users[name] = make_user(f"{name.title()} Mwale")
    founder = group_services.create_group(users["alice"], name="Tiyende Pamodzi")
    group = founder.group
    memberships = {"alice": founder}
    for name, user in users.items():
        if name != "alice":
            memberships[name] = GroupMembership.objects.create(group=group, user=user)
    group_services.assign_role(memberships["bob"], Role.TREASURER, users["alice"])
    if "dan" in memberships:
        group_services.assign_role(memberships["dan"], Role.CHAIRPERSON, users["alice"])

    version = cycle_services.create_rule_draft(group, users["alice"], rules or {})
    cycle_services.publish_rule_version(version, users["alice"])
    start = timezone.localdate() - timedelta(days=2)
    cycle = cycle_services.create_cycle(group, users["alice"], name="2027 first half", start_date=start)
    cycle_members = {name: cycle_services.accept_cycle_rules(cycle, m) for name, m in memberships.items()}
    if activate:
        cycle_services.activate_cycle(cycle, users["alice"])
    cycle.refresh_from_db()
    return World(group=group, cycle=cycle, users=users, memberships=memberships, cycle_members=cycle_members)


@pytest.fixture
def world():
    return build_world()


@pytest.fixture
def make_world():
    return build_world


# --- Money movements through the API ----------------------------------------------------------------

_ref = {"n": 0}


def pay(world: World, payer: str, amount, *, verifier="bob", allocations=None, provider="mtn_momo"):
    """Submit a payment as `payer` and have `verifier` verify it. Default allocation: period-1 savings."""
    _ref["n"] += 1
    r = world.c(payer).post(world.curl("payments/"), {
        "provider": provider, "amount": str(amount), "payment_date": str(timezone.localdate()),
        "provider_reference": f"MP{_ref['n']:08d}",
    }, format="json")
    assert r.status_code == 201, r.data
    payment_id = r.data["id"]
    if verifier is None:
        return payment_id
    allocations = allocations or [{"type": "savings", "amount": str(amount), "obligation_id": str(world.obligation(payer).id)}]
    v = world.c(verifier).post(world.url(f"payments/{payment_id}/verify/"), {"allocations": allocations}, format="json")
    assert v.status_code == 200, v.data
    return payment_id


def borrow(world: World, borrower: str, amount, *, term=3, approver="alice", disburser="bob"):
    r = world.c(borrower).post(world.curl("loan-applications/"), {"amount": str(amount), "term_periods": term}, format="json")
    assert r.status_code == 201, r.data
    a = world.c(approver).post(world.url(f"loan-applications/{r.data['id']}/approve/"), {}, format="json")
    assert a.status_code == 200, a.data
    loan_id = a.data["loan"]["id"]
    if disburser is None:
        return loan_id
    d = world.c(disburser).post(world.url(f"loans/{loan_id}/disburse/"), {
        "provider": "airtel_money", "reference": "DISB1", "disbursed_on": str(timezone.localdate()),
    }, format="json")
    assert d.status_code == 200, d.data
    return loan_id


def trial_balance(world: World) -> dict:
    r = world.c("bob").get(world.url("ledger/trial-balance/"))
    assert r.status_code == 200
    assert r.data["balanced"], r.data
    return {row["code"]: row["balance"] for row in r.data["accounts"]}
