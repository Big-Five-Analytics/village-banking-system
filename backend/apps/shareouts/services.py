"""End-of-cycle share-out (SRS 7.6, SDD 7.5).

For each member:
    surplus           = interest income - group expenses
    surplus share     = surplus split by verified savings (if the group distributes interest)
    gross             = verified savings + surplus share
    interest offset   = min(gross, interest still owed)                  (if offsets are on)
    principal offset  = min(gross - interest offset, principal still owed)
    net payable       = gross - interest offset - principal offset
    residual debt     = what is still owed after the offsets; it is kept, never written off (BR-029)

Interest is offset before principal, the usual order for applying a repayment. The pure calculation
(`calculate`) has no database access so it can be checked against worked examples.
"""

import hashlib
import json
from dataclasses import asdict, dataclass
from decimal import Decimal

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from apps.audit.services import record
from apps.common.exceptions import Conflict, DomainError, Forbidden, NotFound
from apps.common.money import ZERO, allocate_pro_rata, money
from apps.cycles.models import CycleMember, SavingsCycle
from apps.cycles.services import lock_cycle, require_cycle_status
from apps.ledger import services as ledger
from apps.loans.models import Loan, LoanApplication
from apps.loans.services import outstanding
from apps.notifications import events
from apps.payments.models import Payment

from .models import ShareOutApproval, ShareOutBatch, ShareOutPayment, ShareOutStatement


@dataclass
class MemberInput:
    key: str
    savings: Decimal
    principal_owed: Decimal = ZERO
    interest_owed: Decimal = ZERO


@dataclass
class StatementRow:
    key: str
    savings: Decimal
    surplus_share: Decimal
    gross: Decimal
    principal_owed: Decimal
    interest_owed: Decimal
    interest_offset: Decimal
    principal_offset: Decimal
    net_payable: Decimal
    residual_principal: Decimal
    residual_interest: Decimal


def calculate(members: list[MemberInput], *, interest_income: Decimal, expenses: Decimal, distribution: str,
              offset_principal: bool, offset_interest: bool) -> dict:
    surplus = money(interest_income) - money(expenses)
    shares = (
        allocate_pro_rata(surplus, {m.key: m.savings for m in members if m.savings > 0})
        if distribution == "distribute"
        else {}
    )
    rows = []
    for m in members:
        share = shares.get(m.key, ZERO)
        gross = money(m.savings) + share
        if gross < 0:
            raise DomainError(
                "NEGATIVE_SHARE", "Group expenses are larger than this member's savings and share; review the expenses",
                details={"member": m.key, "gross": str(gross)},
            )
        interest_offset = min(gross, money(m.interest_owed)) if offset_interest else ZERO
        principal_offset = min(gross - interest_offset, money(m.principal_owed)) if offset_principal else ZERO
        rows.append(StatementRow(
            key=m.key, savings=money(m.savings), surplus_share=share, gross=gross,
            principal_owed=money(m.principal_owed), interest_owed=money(m.interest_owed),
            interest_offset=interest_offset, principal_offset=principal_offset,
            net_payable=gross - interest_offset - principal_offset,
            residual_principal=money(m.principal_owed) - principal_offset,
            residual_interest=money(m.interest_owed) - interest_offset,
        ))
    distributed = sum(shares.values(), ZERO)
    return {
        "interest_income": money(interest_income),
        "expenses": money(expenses),
        "surplus": surplus,
        "surplus_distributed": distributed,
        "surplus_retained": surplus - distributed,
        "total_savings": sum((r.savings for r in rows), ZERO),
        "total_net_payable": sum((r.net_payable for r in rows), ZERO),
        "total_residual_debt": sum((r.residual_principal + r.residual_interest for r in rows), ZERO),
        "rows": rows,
    }


def _hash(result: dict, config: dict) -> str:
    payload = {
        "config": {k: config[k] for k in ("interest_distribution", "shareout_offset_principal", "shareout_offset_interest")},
        "totals": {k: str(v) for k, v in result.items() if k != "rows"},
        "rows": sorted(({k: str(v) for k, v in asdict(r).items()} for r in result["rows"]), key=lambda r: r["key"]),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _current_calculation(cycle: SavingsCycle) -> tuple[dict, str, dict]:
    """Calculate from the ledger as it stands now. Returns (result, hash, cycle members by key)."""
    group = cycle.group
    cycle_members = {
        str(cm.membership_id): cm
        for cm in CycleMember.objects.filter(cycle=cycle).select_related("membership__user")
    }
    inputs = []
    for key, cm in cycle_members.items():
        m = cm.membership
        inputs.append(MemberInput(
            key=key,
            savings=ledger.balance(group, ledger.MEMBER_SAVINGS, cycle=cycle, membership=m),
            principal_owed=ledger.balance(group, ledger.LOANS, cycle=cycle, membership=m),
            interest_owed=ledger.balance(group, ledger.INTEREST_RECEIVABLE, cycle=cycle, membership=m),
        ))
    config = cycle.config
    result = calculate(
        inputs,
        interest_income=ledger.balance(group, ledger.INTEREST_INCOME, cycle=cycle),
        expenses=ledger.balance(group, ledger.EXPENSES, cycle=cycle),
        distribution=config["interest_distribution"],
        offset_principal=config["shareout_offset_principal"],
        offset_interest=config["shareout_offset_interest"],
    )
    return result, _hash(result, config), cycle_members


def _check_ready(cycle: SavingsCycle) -> None:
    problems = []
    if Payment.objects.filter(cycle=cycle, status=Payment.Status.SUBMITTED).exists():
        problems.append("Some payments are still waiting for verification")
    if Loan.objects.filter(cycle=cycle, status=Loan.Status.APPROVED_UNDISBURSED).exists():
        problems.append("Some approved loans have not been paid out or cancelled")
    if LoanApplication.objects.filter(cycle=cycle, status=LoanApplication.Status.SUBMITTED).exists():
        problems.append("Some loan applications are still waiting for a decision")
    if problems:
        raise DomainError("SHAREOUT_NOT_READY", "; ".join(problems), status=409, details={"problems": problems})


@transaction.atomic
def prepare_batch(cycle: SavingsCycle, actor, *, request=None) -> ShareOutBatch:
    cycle = lock_cycle(cycle.pk)
    require_cycle_status(cycle, SavingsCycle.Status.CLOSING)
    if cycle.shareout_batches.filter(status=ShareOutBatch.Status.APPROVED).exists():
        raise Conflict("SHAREOUT_APPROVED", "The share-out is already approved")
    _check_ready(cycle)
    result, calc_hash, cycle_members = _current_calculation(cycle)
    cycle.shareout_batches.filter(status=ShareOutBatch.Status.DRAFT).update(status=ShareOutBatch.Status.SUPERSEDED)
    version = (cycle.shareout_batches.aggregate(v=Max("version"))["v"] or 0) + 1
    batch = ShareOutBatch.objects.create(
        cycle=cycle, version=version, prepared_by=actor, calculation_hash=calc_hash,
        inputs={k: cycle.config[k] for k in ("interest_distribution", "shareout_offset_principal",
                                             "shareout_offset_interest", "shareout_approvals_required")},
        **{k: v for k, v in result.items() if k != "rows"},
    )
    ShareOutStatement.objects.bulk_create([
        ShareOutStatement(
            batch=batch, cycle_member=cycle_members[r.key], membership_id=r.key,
            **{k: v for k, v in asdict(r).items() if k != "key"},
        )
        for r in result["rows"]
    ])
    record(actor, "shareout.prepared", batch, group=cycle.group, request=request, version=version,
           net_payable=batch.total_net_payable, hash=calc_hash)
    events.shareout_prepared(batch)
    return batch


def _lock_batch(group, batch_id) -> ShareOutBatch:
    batch = ShareOutBatch.objects.select_for_update().filter(cycle__group=group, pk=batch_id).first()
    if batch is None:
        raise NotFound("Share-out")
    return batch


@transaction.atomic
def approve_batch(group, batch_id, approver, *, request=None) -> ShareOutBatch:
    batch = _lock_batch(group, batch_id)
    cycle = lock_cycle(batch.cycle_id)
    require_cycle_status(cycle, SavingsCycle.Status.CLOSING)
    if batch.status != ShareOutBatch.Status.DRAFT:
        raise Conflict("SHAREOUT_NOT_DRAFT", f"This share-out version is {batch.status}")
    if batch.prepared_by_id == approver.pk:
        raise Forbidden("The person who prepared the share-out cannot approve it", code="SELF_APPROVAL")
    if batch.approvals.filter(approver=approver).exists():
        raise Conflict("ALREADY_APPROVED", "You have already approved this share-out")
    _, calc_hash, _ = _current_calculation(cycle)
    if calc_hash != batch.calculation_hash:
        # Something changed in the ledger since the calculation; approving it would pay the wrong amounts.
        raise Conflict("STALE_CALCULATION", "The figures have changed since this share-out was prepared. Recalculate it.")
    ShareOutApproval.objects.create(batch=batch, approver=approver, calculation_hash=calc_hash)
    record(approver, "shareout.approval_recorded", batch, group=group, request=request, version=batch.version)
    if batch.approvals.count() >= batch.inputs["shareout_approvals_required"]:
        _finalize(batch, cycle, approver)
        record(approver, "shareout.approved", batch, group=group, request=request, version=batch.version)
        events.shareout_approved(batch)
    return batch


def _offset_lines(cycle, membership, account: str, amount: Decimal, owed_index: int) -> list:
    """Spread an offset across the member's loans, oldest first."""
    lines = []
    loans = Loan.objects.filter(cycle=cycle, cycle_member__membership=membership, status=Loan.Status.ACTIVE).order_by("approved_at")
    remaining = amount
    for loan in loans:
        if remaining <= 0:
            break
        owed = outstanding(loan)[owed_index]
        take = min(owed, remaining)
        if take > 0:
            lines.append(ledger.Cr(account, take, membership=membership, loan=loan))
            remaining -= take
    if remaining != 0:
        raise DomainError("OFFSET_MISMATCH", "Loan balances do not match the share-out statement; recalculate")
    return lines


def _finalize(batch: ShareOutBatch, cycle: SavingsCycle, actor) -> None:
    lines = []
    # Close income and expenses into group surplus.
    if batch.interest_income:
        lines.append(ledger.Dr(ledger.INTEREST_INCOME, batch.interest_income))
    if batch.expenses:
        lines.append(ledger.Cr(ledger.EXPENSES, batch.expenses))
    if batch.surplus > 0:
        lines.append(ledger.Cr(ledger.SURPLUS, batch.surplus))
    elif batch.surplus < 0:
        lines.append(ledger.Dr(ledger.SURPLUS, -batch.surplus))
    # Each member: savings and surplus share out; loan offsets and the payable in.
    for s in batch.statements.select_related("membership"):
        m = s.membership
        if s.savings:
            lines.append(ledger.Dr(ledger.MEMBER_SAVINGS, s.savings, membership=m))
        if s.surplus_share > 0:
            lines.append(ledger.Dr(ledger.SURPLUS, s.surplus_share, membership=m))
        elif s.surplus_share < 0:
            lines.append(ledger.Cr(ledger.SURPLUS, -s.surplus_share, membership=m))
        if s.interest_offset:
            lines += _offset_lines(cycle, m, ledger.INTEREST_RECEIVABLE, s.interest_offset, 1)
        if s.principal_offset:
            lines += _offset_lines(cycle, m, ledger.LOANS, s.principal_offset, 0)
        if s.net_payable:
            lines.append(ledger.Cr(ledger.SHAREOUT_PAYABLE, s.net_payable, membership=m))
    if lines:
        batch.journal_entry = ledger.post(
            cycle.group, cycle=cycle, description=f"Share-out, version {batch.version}", source=batch,
            lines=lines, actor=actor,
        )
    batch.status = ShareOutBatch.Status.APPROVED
    batch.approved_at = timezone.now()
    batch.save(update_fields=["status", "approved_at", "journal_entry"])
    for loan in Loan.objects.filter(cycle=cycle, status=Loan.Status.ACTIVE):
        principal, interest = outstanding(loan)
        if principal == 0 and interest == 0:
            loan.status, loan.settled_at = Loan.Status.SETTLED, timezone.now()
        else:
            loan.carried_forward = True  # residual debt stays owed (BR-029)
        loan.save(update_fields=["status", "settled_at", "carried_forward"])


def _lock_statement(group, statement_id) -> ShareOutStatement:
    statement = (
        ShareOutStatement.objects.select_for_update()
        .select_related("batch__cycle", "membership__user")
        .filter(batch__cycle__group=group, pk=statement_id)
        .first()
    )
    if statement is None:
        raise NotFound("Share-out statement")
    return statement


@transaction.atomic
def record_payout(group, statement_id, actor, *, provider: str, reference: str, paid_on, request=None) -> ShareOutPayment:
    statement = _lock_statement(group, statement_id)
    cycle = lock_cycle(statement.batch.cycle_id)
    if statement.batch.status != ShareOutBatch.Status.APPROVED:
        raise Conflict("SHAREOUT_NOT_APPROVED", "Payouts can be recorded only after the share-out is approved")
    if statement.net_payable <= 0:
        raise DomainError("NOTHING_PAYABLE", "Nothing is payable to this member")
    if ShareOutPayment.objects.filter(statement=statement).exists():
        raise Conflict("ALREADY_PAID", "A payout is already recorded for this member")
    if paid_on > timezone.localdate():
        raise DomainError("FUTURE_DATE", "The payout date cannot be in the future")
    payout = ShareOutPayment(
        statement=statement, amount=statement.net_payable, provider=provider, reference=reference,
        paid_on=paid_on, recorded_by=actor,
    )
    payout.journal_entry = ledger.post(
        group, cycle=cycle, description=f"Share-out paid to {statement.membership.user.full_name}", source=payout,
        lines=[
            ledger.Dr(ledger.SHAREOUT_PAYABLE, statement.net_payable, membership=statement.membership),
            ledger.Cr(ledger.CASH, statement.net_payable),
        ],
        actor=actor, entry_date=paid_on,
    )
    payout.save()
    record(actor, "shareout.payout_recorded", payout, group=group, request=request, amount=payout.amount)
    events.payout_recorded(payout)
    return payout


@transaction.atomic
def confirm_payout(group, statement_id, actor, *, is_officer: bool, request=None) -> ShareOutPayment:
    statement = _lock_statement(group, statement_id)
    payout = ShareOutPayment.objects.select_for_update().filter(statement=statement).first()
    if payout is None:
        raise NotFound("Payout")
    is_recipient = statement.membership.user_id == actor.pk
    if not is_recipient and not (is_officer and payout.recorded_by_id != actor.pk):
        raise Forbidden("Only the member, or an officer who did not record the payout, can confirm it")
    if payout.confirmed_at:
        raise Conflict("ALREADY_CONFIRMED", "This payout is already confirmed")
    payout.confirmed_at = timezone.now()
    payout.confirmed_by = actor
    payout.save(update_fields=["confirmed_at", "confirmed_by"])
    record(actor, "shareout.payout_confirmed", payout, group=group, request=request)
    return payout


@transaction.atomic
def complete_cycle(cycle: SavingsCycle, actor, *, request=None) -> SavingsCycle:
    cycle = lock_cycle(cycle.pk)
    require_cycle_status(cycle, SavingsCycle.Status.CLOSING)
    batch = cycle.shareout_batches.filter(status=ShareOutBatch.Status.APPROVED).first()
    if batch is None:
        raise DomainError("SHAREOUT_NOT_APPROVED", "Approve the share-out first", status=409)
    unpaid = batch.statements.filter(net_payable__gt=0, payment__isnull=True).count()
    if unpaid:
        raise DomainError("PAYOUTS_OUTSTANDING", f"{unpaid} member payout(s) have not been recorded", status=409)
    cycle.status = SavingsCycle.Status.COMPLETED
    cycle.completed_at = timezone.now()
    cycle.save(update_fields=["status", "completed_at"])
    unconfirmed = batch.statements.filter(payment__confirmed_at__isnull=True, net_payable__gt=0).count()
    record(actor, "cycle.completed", cycle, group=cycle.group, request=request, unconfirmed_payouts=unconfirmed)
    return cycle
