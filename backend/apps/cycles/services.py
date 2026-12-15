import calendar
import hashlib
import json
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from apps.audit.services import record
from apps.common.exceptions import Conflict, DomainError
from apps.common.money import ZERO, format_amount, money

from . import rules as rule_config
from .models import (
    ContributionObligation,
    CycleMember,
    CyclePeriod,
    DeclarationRevision,
    GroupRuleVersion,
    MemberPeriodDeclaration,
    SavingsCycle,
)


# --- Rule versions --------------------------------------------------------------------------------

def current_rule_version(group) -> GroupRuleVersion | None:
    return (
        GroupRuleVersion.objects.filter(group=group, status=GroupRuleVersion.Status.PUBLISHED)
        .order_by("-version_number")
        .first()
    )


def rules_hash(config: dict) -> str:
    return hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()


def joining_conditions(version: GroupRuleVersion | None) -> dict | None:
    """A plain-language summary of the group's rules, shown before someone asks to join."""
    if version is None:
        return None
    c = version.configuration
    currency = version.group.currency
    savings = {
        "fixed": f"Save {format_amount(Decimal(c['savings_amount']), currency)} every period",
        "minimum": f"Save at least {format_amount(Decimal(c['savings_amount']), currency)} every period",
        "variable": "Save the amount you declare each period",
    }[c["savings_policy"]]
    lines = [f"{c['period_count']} {c['contribution_frequency']} periods per cycle", savings]
    if rule_config.lending_enabled(c):
        lines.append(
            f"Loans charge {c['interest_rate_percent']}% interest per period "
            f"({'on the original amount' if c['interest_method'] == 'flat' else 'on the remaining balance'})"
        )
    lines.append(
        "Interest earned is shared out at the end of the cycle"
        if c["interest_distribution"] == "distribute"
        else "Interest earned is kept by the group"
    )
    return {
        "rule_version": version.version_number,
        "summary": lines,
        "agreement_text": c.get("agreement_text", ""),
    }


def _validated_config(data: dict) -> dict:
    serializer = rule_config.RuleConfigSerializer(data=data)
    serializer.is_valid(raise_exception=True)
    return rule_config.to_storable(serializer.validated_data)


@transaction.atomic
def create_rule_draft(group, actor, config: dict, *, request=None) -> GroupRuleVersion:
    if GroupRuleVersion.objects.filter(group=group, status=GroupRuleVersion.Status.DRAFT).exists():
        raise Conflict("DRAFT_EXISTS", "This group already has a draft rule version. Edit or publish it first.")
    base = current_rule_version(group)
    merged = {**(base.configuration if base else {}), **config}
    next_number = (GroupRuleVersion.objects.filter(group=group).aggregate(n=Max("version_number"))["n"] or 0) + 1
    version = GroupRuleVersion.objects.create(
        group=group, version_number=next_number, configuration=_validated_config(merged), created_by=actor
    )
    record(actor, "rules.drafted", version, group=group, request=request, version=next_number)
    return version


@transaction.atomic
def update_rule_draft(version: GroupRuleVersion, actor, config: dict, *, request=None) -> GroupRuleVersion:
    if version.status != GroupRuleVersion.Status.DRAFT:
        raise Conflict("RULES_PUBLISHED", "Published rules cannot be changed; create a new version")
    version.configuration = _validated_config({**version.configuration, **config})
    version.save(update_fields=["configuration"])
    record(actor, "rules.draft_updated", version, group=version.group, request=request, fields=sorted(config))
    return version


@transaction.atomic
def publish_rule_version(version: GroupRuleVersion, actor, *, request=None) -> GroupRuleVersion:
    if version.status != GroupRuleVersion.Status.DRAFT:
        raise Conflict("RULES_PUBLISHED", "This version is already published")
    version.status = GroupRuleVersion.Status.PUBLISHED
    version.published_at = timezone.now()
    version.save(update_fields=["status", "published_at"])
    record(actor, "rules.published", version, group=version.group, request=request, hash=rules_hash(version.configuration))
    return version


# --- Cycles and periods ---------------------------------------------------------------------------

def _add_months(d: date, months: int) -> date:
    month_index = d.month - 1 + months
    year, month = d.year + month_index // 12, month_index % 12 + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def period_starts(start: date, frequency: str, count: int) -> list[date]:
    if frequency == "monthly":
        return [_add_months(start, i) for i in range(count + 1)]
    step = 14 if frequency == "biweekly" else 7
    return [start + timedelta(days=step * i) for i in range(count + 1)]


@transaction.atomic
def create_cycle(group, actor, *, name: str, start_date: date, request=None) -> SavingsCycle:
    rules = current_rule_version(group)
    if rules is None:
        raise DomainError("NO_PUBLISHED_RULES", "Publish the group's rules before creating a cycle")
    config = rules.configuration
    if config["model_type"] not in rule_config.SUPPORTED_MODEL_TYPES:
        raise DomainError("MODEL_NOT_SUPPORTED", "Rotating savings cycles are not available yet")
    starts = period_starts(start_date, config["contribution_frequency"], config["period_count"])
    cycle = SavingsCycle.objects.create(
        group=group, rule_version=rules, name=name, start_date=start_date,
        end_date=starts[-1] - timedelta(days=1), created_by=actor,
    )
    for number, (p_start, next_start) in enumerate(zip(starts, starts[1:]), start=1):
        p_end = next_start - timedelta(days=1)
        CyclePeriod.objects.create(
            cycle=cycle, number=number, start_date=p_start, end_date=p_end,
            declaration_deadline=min(p_start + timedelta(days=config["declaration_deadline_days"]), p_end),
            due_date=min(p_start + timedelta(days=config["payment_due_days"]), p_end),
        )
    record(actor, "cycle.created", cycle, group=group, request=request, rule_version=rules.version_number)
    return cycle


def _initial_due(config: dict) -> Decimal:
    return money(config["savings_amount"]) if config["savings_policy"] in ("fixed", "minimum") else ZERO


def _create_obligations(cycle_member: CycleMember) -> None:
    cycle = cycle_member.cycle
    amount = _initial_due(cycle.config)
    for period in cycle.periods.filter(status=CyclePeriod.Status.OPEN):
        ContributionObligation.objects.get_or_create(
            cycle_member=cycle_member, period=period, defaults={"amount_due": amount, "due_date": period.due_date}
        )


@transaction.atomic
def accept_cycle_rules(cycle: SavingsCycle, membership, *, request=None) -> CycleMember:
    if cycle.status not in (SavingsCycle.Status.DRAFT, SavingsCycle.Status.ACTIVE):
        raise DomainError("CYCLE_NOT_OPEN", f"This cycle is {cycle.status}; members can no longer join it")
    existing = CycleMember.objects.filter(cycle=cycle, membership=membership).first()
    if existing:
        raise Conflict("ALREADY_IN_CYCLE", "You have already accepted this cycle's rules")
    cycle_member = CycleMember.objects.create(
        cycle=cycle, membership=membership, rules_accepted_at=timezone.now(), rules_hash=rules_hash(cycle.config)
    )
    if cycle.status == SavingsCycle.Status.ACTIVE:
        _create_obligations(cycle_member)
    record(membership.user, "cycle.rules_accepted", cycle_member, group=cycle.group, request=request,
           rule_version=cycle.rule_version.version_number)
    return cycle_member


@transaction.atomic
def activate_cycle(cycle: SavingsCycle, actor, *, request=None) -> SavingsCycle:
    cycle = SavingsCycle.objects.select_for_update().get(pk=cycle.pk)
    if cycle.status != SavingsCycle.Status.DRAFT:
        raise Conflict("CYCLE_NOT_DRAFT", f"This cycle is already {cycle.status}")
    if SavingsCycle.objects.filter(group=cycle.group, status__in=["active", "closing"]).exists():
        raise Conflict("CYCLE_ALREADY_RUNNING", "Finish the group's current cycle before starting another")
    if not cycle.members.exists():
        raise DomainError("NO_CYCLE_MEMBERS", "At least one member must accept the cycle rules before it starts")
    rule_config.RuleConfigSerializer(data=cycle.config).is_valid(raise_exception=True)  # FR-CYC-006
    cycle.status = SavingsCycle.Status.ACTIVE
    cycle.activated_at = timezone.now()
    cycle.save(update_fields=["status", "activated_at"])
    for cycle_member in cycle.members.filter(status=CycleMember.Status.ACTIVE):
        _create_obligations(cycle_member)
    record(actor, "cycle.activated", cycle, group=cycle.group, request=request, members=cycle.members.count())
    return cycle


def lock_cycle(cycle_id) -> SavingsCycle:
    """Serialize financial writes that depend on cycle-wide totals (lending capacity, share-out)."""
    return SavingsCycle.objects.select_for_update().select_related("rule_version", "group").get(pk=cycle_id)


def require_cycle_status(cycle: SavingsCycle, *statuses) -> None:
    if cycle.status not in statuses:
        raise DomainError("CYCLE_STATUS", f"This action is not allowed while the cycle is {cycle.status}", status=409)


# --- Declarations ---------------------------------------------------------------------------------

@transaction.atomic
def submit_declaration(cycle_member: CycleMember, period: CyclePeriod, values: dict, actor, *, request=None):
    cycle = cycle_member.cycle
    require_cycle_status(cycle, SavingsCycle.Status.ACTIVE)
    if period.status != CyclePeriod.Status.OPEN:
        raise DomainError("PERIOD_CLOSED", "This period is closed")
    if timezone.localdate() > period.declaration_deadline:
        raise DomainError("DECLARATION_DEADLINE_PASSED", f"Declarations closed on {period.declaration_deadline:%d %b %Y}")
    config = cycle.config
    if values["requested_borrowing"] > 0 and not rule_config.lending_enabled(config):
        raise DomainError("LENDING_DISABLED", "This group's cycle does not offer loans")
    declaration = MemberPeriodDeclaration.objects.select_for_update().filter(cycle_member=cycle_member, period=period).first()
    if declaration is None:
        declaration = MemberPeriodDeclaration.objects.create(cycle_member=cycle_member, period=period, **values)
    else:
        if not config["allow_declaration_amendments"]:
            raise DomainError("AMENDMENTS_NOT_ALLOWED", "This group does not allow declarations to be changed")
        for key, value in values.items():
            setattr(declaration, key, value)
        declaration.revision += 1
        declaration.save()
    DeclarationRevision.objects.create(declaration=declaration, revision=declaration.revision, submitted_by=actor, **values)

    # The declaration sets what is due only where the savings policy lets members choose an amount.
    obligation = ContributionObligation.objects.select_for_update().get(cycle_member=cycle_member, period=period)
    policy = config["savings_policy"]
    if policy == "variable":
        obligation.amount_due = money(values["declared_savings"])
    elif policy == "minimum":
        obligation.amount_due = max(money(config["savings_amount"]), money(values["declared_savings"]))
    obligation.save(update_fields=["amount_due"])
    record(actor, "declaration.submitted", declaration, group=cycle.group, request=request, revision=declaration.revision)
    return declaration


def obligation_status(amount_due: Decimal, paid: Decimal, due_date: date) -> str:
    if amount_due <= 0:
        return "nothing_due"
    if paid >= amount_due:
        return "paid"
    if paid > 0:
        return "partially_paid" if timezone.localdate() <= due_date else "overdue"
    return "overdue" if timezone.localdate() > due_date else "pending"
