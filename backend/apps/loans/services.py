"""Lending (SRS 7.5, SDD 7.3-7.4).

Available lending capacity:

    ceiling   = verified savings x lending_ceiling_percent
    exposure  = (outstanding principal if relending is on, else principal disbursed this cycle)
                + approved-but-undisbursed loans
                + pending applications            (only if the group reserves capacity for them)
    cash room = recorded cash - protected reserve - approved-but-undisbursed - pending (same switch)
    available = max(0, min(ceiling - exposure, cash room))

The SDD formula subtracts approved commitments only on the exposure side. They are subtracted from cash
too, because cash promised to an approved borrower cannot be lent again before it is paid out.

Capacity is recomputed while holding a lock on the cycle row, at approval and again at disbursement,
so two officers acting at the same moment cannot both use the last of the money (SDD 13.5).
"""

from decimal import Decimal

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

from apps.audit.services import record
from apps.common.exceptions import Conflict, DomainError, Forbidden, NotFound
from apps.common.money import ZERO, money
from apps.cycles import rules as rule_config
from apps.cycles.models import CycleMember, CyclePeriod, SavingsCycle
from apps.cycles.services import lock_cycle, require_cycle_status
from apps.ledger import services as ledger
from apps.notifications import events

from .models import InterestAssessment, Loan, LoanApplication, LoanDecision, LoanDisbursement


# --- Capacity -------------------------------------------------------------------------------------

def lending_capacity(cycle: SavingsCycle, *, exclude_application=None, exclude_loan=None) -> dict:
    config = cycle.config
    group = cycle.group
    verified_savings = ledger.balance(group, ledger.MEMBER_SAVINGS, cycle=cycle)
    cash = ledger.balance(group, ledger.CASH, cycle=cycle)
    outstanding_principal = ledger.balance(group, ledger.LOANS, cycle=cycle)
    disbursed = money(
        LoanDisbursement.objects.filter(loan__cycle=cycle).aggregate(t=Sum("amount"))["t"] or ZERO
    )
    undisbursed_qs = Loan.objects.filter(cycle=cycle, status=Loan.Status.APPROVED_UNDISBURSED)
    if exclude_loan is not None:
        undisbursed_qs = undisbursed_qs.exclude(pk=exclude_loan.pk)
    approved_undisbursed = money(undisbursed_qs.aggregate(t=Sum("principal"))["t"] or ZERO)
    pending = ZERO
    if config["pending_applications_reserve_capacity"]:
        pending_qs = LoanApplication.objects.filter(cycle=cycle, status=LoanApplication.Status.SUBMITTED)
        if exclude_application is not None:
            pending_qs = pending_qs.exclude(pk=exclude_application.pk)
        pending = money(pending_qs.aggregate(t=Sum("requested_amount"))["t"] or ZERO)

    ceiling = money(verified_savings * rule_config.dec(config, "lending_ceiling_percent") / Decimal(100))
    used = outstanding_principal if config["relending_enabled"] else disbursed
    exposure = used + approved_undisbursed + pending
    reserve = rule_config.dec(config, "protected_reserve_amount")
    cash_room = cash - reserve - approved_undisbursed - pending
    available = max(ZERO, min(ceiling - exposure, cash_room)) if rule_config.lending_enabled(config) else ZERO
    return {
        "available": money(available),
        "lending_enabled": rule_config.lending_enabled(config),
        "verified_savings": verified_savings,
        "ceiling_percent": config["lending_ceiling_percent"],
        "ceiling": ceiling,
        "relending_enabled": config["relending_enabled"],
        "outstanding_principal": outstanding_principal,
        "principal_disbursed": disbursed,
        "approved_undisbursed": approved_undisbursed,
        "pending_applications": pending,
        "exposure": money(exposure),
        "recorded_cash": cash,
        "protected_reserve": money(reserve),
        "cash_available": money(cash_room),
    }


def _require_capacity(amount: Decimal, capacity: dict) -> None:
    if amount > capacity["available"]:
        raise DomainError(
            "LOAN_CAPACITY_EXCEEDED",
            f"The group can lend at most {capacity['available']} right now",
            status=409,
            details={k: str(v) for k, v in capacity.items()},
        )


# --- Applications and approvals -------------------------------------------------------------------

@transaction.atomic
def apply_for_loan(cycle_member: CycleMember, actor, *, amount, term_periods: int, purpose: str = "", request=None):
    cycle = lock_cycle(cycle_member.cycle_id)
    require_cycle_status(cycle, SavingsCycle.Status.ACTIVE)
    config = cycle.config
    if not rule_config.lending_enabled(config):
        raise DomainError("LENDING_DISABLED", "This group's cycle does not offer loans")
    amount = money(amount)
    if amount <= 0:
        raise DomainError("INVALID_AMOUNT", "Amount must be more than zero")
    if term_periods < 1 or term_periods > config["max_loan_term_periods"]:
        raise DomainError("INVALID_TERM", f"Choose a term of 1 to {config['max_loan_term_periods']} periods")
    if LoanApplication.objects.filter(cycle_member=cycle_member, status=LoanApplication.Status.SUBMITTED).exists():
        raise Conflict("APPLICATION_PENDING", "You already have a loan application waiting for a decision")
    _require_capacity(amount, lending_capacity(cycle))
    application = LoanApplication.objects.create(
        group=cycle.group, cycle=cycle, cycle_member=cycle_member, requested_amount=amount,
        term_periods=term_periods, purpose=purpose,
    )
    record(actor, "loan.applied", application, group=cycle.group, request=request, amount=amount, term=term_periods)
    events.loan_applied(application)
    return application


@transaction.atomic
def decide_application(group, application_id, approver, *, approve: bool, amount=None, reason: str = "", request=None):
    application = (
        LoanApplication.objects.select_for_update()
        .select_related("cycle_member__membership")
        .filter(group=group, pk=application_id)
        .first()
    )
    if application is None:
        raise NotFound("Loan application")
    cycle = lock_cycle(application.cycle_id)
    require_cycle_status(cycle, SavingsCycle.Status.ACTIVE)
    if application.status != LoanApplication.Status.SUBMITTED:
        raise Conflict("APPLICATION_NOT_PENDING", f"This application is already {application.status}")
    if application.cycle_member.membership.user_id == approver.pk:
        raise Forbidden("You cannot decide on your own loan", code="SELF_APPROVAL")  # BR-021
    if LoanDecision.objects.filter(application=application, approver=approver).exists():
        raise Conflict("ALREADY_DECIDED", "You have already given your decision on this application")

    if not approve:
        if not reason.strip():
            raise DomainError("REASON_REQUIRED", "Give the member a reason for the rejection")
        LoanDecision.objects.create(application=application, approver=approver, decision="reject", reason=reason)
        application.status = LoanApplication.Status.REJECTED
        application.decided_at = timezone.now()
        application.save(update_fields=["status", "decided_at"])
        record(approver, "loan.rejected", application, group=group, reason=reason, request=request)
        events.loan_decided(application, None, reason)
        return application, None

    approved_amount = money(amount) if amount is not None else application.requested_amount
    if approved_amount <= 0 or approved_amount > application.requested_amount:
        raise DomainError("INVALID_AMOUNT", "The approved amount must be more than zero and no more than requested")
    LoanDecision.objects.create(
        application=application, approver=approver, decision="approve", approved_amount=approved_amount, reason=reason
    )
    record(approver, "loan.approval_recorded", application, group=group, request=request, amount=approved_amount)
    approvals = application.decisions.filter(decision="approve")
    if approvals.count() < cycle.config["loan_approvals_required"]:
        return application, None

    principal = min(d.approved_amount for d in approvals)
    _require_capacity(principal, lending_capacity(cycle, exclude_application=application))
    application.status = LoanApplication.Status.APPROVED
    application.decided_at = timezone.now()
    application.save(update_fields=["status", "decided_at"])
    loan = Loan.objects.create(
        application=application, group=group, cycle=cycle, cycle_member=application.cycle_member,
        principal=principal, interest_method=cycle.config["interest_method"],
        interest_rate_percent=rule_config.dec(cycle.config, "interest_rate_percent"),
        term_periods=application.term_periods, approved_at=timezone.now(),
    )
    record(approver, "loan.approved", loan, group=group, request=request, principal=principal)
    events.loan_decided(application, loan)
    return application, loan


@transaction.atomic
def withdraw_application(application: LoanApplication, actor, *, request=None):
    application = LoanApplication.objects.select_for_update().get(pk=application.pk)
    if application.status != LoanApplication.Status.SUBMITTED:
        raise Conflict("APPLICATION_NOT_PENDING", f"This application is already {application.status}")
    application.status = LoanApplication.Status.WITHDRAWN
    application.decided_at = timezone.now()
    application.save(update_fields=["status", "decided_at"])
    record(actor, "loan.withdrawn", application, group=application.group, request=request)
    return application


# --- Disbursement ---------------------------------------------------------------------------------

def _lock_loan(group, loan_id) -> Loan:
    loan = (
        Loan.objects.select_for_update()
        .select_related("cycle_member__membership__user")
        .filter(group=group, pk=loan_id)
        .first()
    )
    if loan is None:
        raise NotFound("Loan")
    return loan


def _due_date(cycle: SavingsCycle, disbursed_on, term_periods: int):
    periods = list(cycle.periods.order_by("number"))
    start = next((p for p in periods if p.start_date <= disbursed_on <= p.end_date), periods[0])
    last_index = min(start.number - 1 + term_periods - 1, len(periods) - 1)
    return periods[last_index].end_date


@transaction.atomic
def disburse_loan(group, loan_id, actor, *, provider: str, reference: str, disbursed_on, request=None) -> Loan:
    loan = _lock_loan(group, loan_id)
    cycle = lock_cycle(loan.cycle_id)
    require_cycle_status(cycle, SavingsCycle.Status.ACTIVE)
    if loan.status != Loan.Status.APPROVED_UNDISBURSED:
        raise Conflict("LOAN_NOT_AWAITING_DISBURSEMENT", f"This loan is {loan.status}")
    if loan.cycle_member.membership.user_id == actor.pk:
        raise Forbidden("Another officer must record the payout of your own loan", code="SELF_DISBURSEMENT")
    if disbursed_on > timezone.localdate():
        raise DomainError("FUTURE_DATE", "The payout date cannot be in the future")
    if not (cycle.start_date <= disbursed_on <= cycle.end_date):
        raise DomainError("DATE_OUTSIDE_CYCLE", "The payout date must fall within the cycle")
    _require_capacity(loan.principal, lending_capacity(cycle, exclude_loan=loan))
    membership = loan.cycle_member.membership
    disbursement = LoanDisbursement(
        loan=loan, amount=loan.principal, provider=provider, reference=reference,
        disbursed_on=disbursed_on, recorded_by=actor,
    )
    disbursement.journal_entry = ledger.post(
        group, cycle=cycle, description=f"Loan to {membership.user.full_name}", source=disbursement,
        lines=[
            ledger.Dr(ledger.LOANS, loan.principal, membership=membership, loan=loan),
            ledger.Cr(ledger.CASH, loan.principal),
        ],
        actor=actor, entry_date=disbursed_on,
    )
    disbursement.save()
    loan.status = Loan.Status.ACTIVE
    loan.disbursed_at = timezone.now()
    loan.due_date = _due_date(cycle, disbursed_on, loan.term_periods)
    loan.save(update_fields=["status", "disbursed_at", "due_date"])
    record(actor, "loan.disbursed", loan, group=group, request=request, amount=loan.principal, reference=reference)
    events.loan_disbursed(loan)
    return loan


@transaction.atomic
def cancel_loan(group, loan_id, actor, reason: str, *, request=None) -> Loan:
    if not reason.strip():
        raise DomainError("REASON_REQUIRED", "Give a reason for cancelling the loan")
    loan = _lock_loan(group, loan_id)
    if loan.status != Loan.Status.APPROVED_UNDISBURSED:
        raise Conflict("LOAN_ALREADY_DISBURSED", "Only loans that have not been paid out can be cancelled")
    loan.status = Loan.Status.CANCELLED
    loan.save(update_fields=["status"])
    record(actor, "loan.cancelled", loan, group=group, reason=reason, request=request)
    return loan


# --- Interest, balances, settlement ---------------------------------------------------------------

def outstanding(loan: Loan) -> tuple[Decimal, Decimal]:
    return (
        ledger.balance(loan.group, ledger.LOANS, loan=loan),
        ledger.balance(loan.group, ledger.INTEREST_RECEIVABLE, loan=loan),
    )


def settle_if_repaid(loan: Loan) -> None:
    principal, interest = outstanding(loan)
    if loan.status == Loan.Status.ACTIVE and principal == 0 and interest == 0:
        loan.status = Loan.Status.SETTLED
        loan.settled_at = timezone.now()
        loan.save(update_fields=["status", "settled_at"])


def interest_for_period(loan: Loan) -> tuple[Decimal, Decimal]:
    """(basis, amount). Flat: on the original principal. Reducing balance: on principal still owed."""
    basis = loan.principal if loan.interest_method == "flat" else outstanding(loan)[0]
    return money(basis), money(basis * loan.interest_rate_percent / Decimal(100))


@transaction.atomic
def close_period(cycle: SavingsCycle, period: CyclePeriod, actor, *, request=None) -> dict:
    """Assess this period's interest on every active loan, then close the period.

    A loan is charged for each period from the one it was paid out in, up to its term. Penalties for
    late repayment are not charged (SRS OD-08 is open).
    """
    cycle = lock_cycle(cycle.pk)
    require_cycle_status(cycle, SavingsCycle.Status.ACTIVE)
    period = CyclePeriod.objects.select_for_update().get(pk=period.pk)
    if period.status != CyclePeriod.Status.OPEN:
        raise Conflict("PERIOD_CLOSED", "This period is already closed")
    earlier_open = cycle.periods.filter(number__lt=period.number, status=CyclePeriod.Status.OPEN).exists()
    if earlier_open:
        raise DomainError("EARLIER_PERIOD_OPEN", "Close earlier periods first", status=409)
    loans = (
        Loan.objects.filter(cycle=cycle, status=Loan.Status.ACTIVE, disbursement__disbursed_on__lte=period.end_date)
        .annotate(n=Count("interest_assessments"))
        .select_related("cycle_member__membership__user")
    )
    assessed = []
    for loan in loans:
        if loan.n >= loan.term_periods or loan.interest_assessments.filter(period=period).exists():
            continue
        basis, amount = interest_for_period(loan)
        assessment = InterestAssessment(
            loan=loan, period=period, method=loan.interest_method, basis_amount=basis,
            rate_percent=loan.interest_rate_percent, amount=amount,
        )
        if amount > 0:
            membership = loan.cycle_member.membership
            assessment.journal_entry = ledger.post(
                cycle.group, cycle=cycle,
                description=f"Interest, period {period.number}: {membership.user.full_name}",
                source=assessment,
                lines=[
                    ledger.Dr(ledger.INTEREST_RECEIVABLE, amount, membership=membership, loan=loan),
                    ledger.Cr(ledger.INTEREST_INCOME, amount),
                ],
                actor=actor, entry_date=period.end_date,
            )
        assessment.save()
        if amount > 0:
            events.interest_charged(loan, period.number, amount)
        assessed.append({"loan_id": str(loan.pk), "basis": basis, "amount": amount})
    period.status = CyclePeriod.Status.CLOSED
    period.closed_at = timezone.now()
    period.save(update_fields=["status", "closed_at"])
    record(actor, "period.closed", period, group=cycle.group, request=request, interest_assessed=len(assessed))
    return {"period": period.number, "status": period.status, "interest_assessments": assessed}


def member_has_open_loans(membership) -> bool:
    return (
        LoanApplication.objects.filter(cycle_member__membership=membership, status=LoanApplication.Status.SUBMITTED).exists()
        or Loan.objects.filter(
            cycle_member__membership=membership,
            status__in=[Loan.Status.APPROVED_UNDISBURSED, Loan.Status.ACTIVE],
        ).exists()
    )


def loan_data(loan: Loan) -> dict:
    principal_due, interest_due = outstanding(loan)
    return {
        "id": str(loan.pk),
        "application_id": str(loan.application_id),
        "membership_id": str(loan.cycle_member.membership_id),
        "member_name": loan.cycle_member.membership.user.full_name,
        "principal": loan.principal,
        "interest_method": loan.interest_method,
        "interest_rate_percent": loan.interest_rate_percent,
        "term_periods": loan.term_periods,
        "status": loan.status,
        "approved_at": loan.approved_at,
        "disbursed_at": loan.disbursed_at,
        "due_date": loan.due_date,
        "carried_forward": loan.carried_forward,
        "outstanding_principal": principal_due,
        "outstanding_interest": interest_due,
        "interest_charged": money(loan.interest_assessments.aggregate(t=Sum("amount"))["t"] or ZERO),
    }


def member_position(cycle_member: CycleMember) -> dict:
    """A member's savings and loans in a cycle, from posted ledger lines only (BR-032)."""
    cycle = cycle_member.cycle
    membership = cycle_member.membership
    loans = Loan.objects.filter(cycle_member=cycle_member).exclude(status=Loan.Status.CANCELLED).select_related(
        "cycle_member__membership__user"
    )
    loan_rows = [loan_data(l) for l in loans]
    return {
        "cycle_id": str(cycle.pk),
        "membership_id": str(membership.pk),
        "verified_savings": ledger.balance(cycle.group, ledger.MEMBER_SAVINGS, cycle=cycle, membership=membership),
        "outstanding_principal": money(sum((r["outstanding_principal"] for r in loan_rows), ZERO)),
        "outstanding_interest": money(sum((r["outstanding_interest"] for r in loan_rows), ZERO)),
        "loans": loan_rows,
        "pending_payments": cycle_member.payments.filter(status="submitted").count(),
    }
