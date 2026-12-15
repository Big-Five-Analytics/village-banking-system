"""External payments: submit -> verify (ledger posting) or reject; verified payments can be reversed.

VillageCycle records payments made outside the platform. It never moves money and never claims a
payment reached a provider account (SRS 3.6).
"""

from collections import defaultdict
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from apps.audit.services import record
from apps.common.exceptions import Conflict, DomainError, Forbidden, NotFound
from apps.common.money import ZERO, money
from apps.cycles.models import ContributionObligation, SavingsCycle
from apps.cycles.services import lock_cycle, require_cycle_status
from apps.ledger import services as ledger
from apps.loans.models import Loan
from apps.notifications import events

from .models import Payment, PaymentAllocation, PaymentReview

_EVIDENCE_SIGNATURES = {
    b"\xff\xd8\xff": "image/jpeg",
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"%PDF-": "application/pdf",
}


def check_evidence(upload) -> None:
    if upload is None:
        return
    if upload.size > settings.MAX_EVIDENCE_BYTES:
        raise DomainError("EVIDENCE_TOO_LARGE", f"Evidence must be under {settings.MAX_EVIDENCE_BYTES // (1024 * 1024)} MB")
    head = upload.read(16)
    upload.seek(0)
    if not any(head.startswith(sig) for sig in _EVIDENCE_SIGNATURES):
        raise DomainError("EVIDENCE_TYPE", "Evidence must be a JPEG or PNG photo, or a PDF")


def paid_by_obligation(obligation_ids) -> dict:
    rows = (
        PaymentAllocation.objects.filter(
            obligation_id__in=obligation_ids, reversed_at__isnull=True, payment__status=Payment.Status.VERIFIED
        )
        .values("obligation_id")
        .annotate(total=Sum("amount"))
    )
    return {r["obligation_id"]: money(r["total"]) for r in rows}


def submit_payment(cycle_member, actor, *, provider, amount, payment_date, provider_reference="",
                   receiving_account="", note="", allocation_intent=None, evidence=None, request=None) -> Payment:
    cycle = cycle_member.cycle
    require_cycle_status(cycle, SavingsCycle.Status.ACTIVE, SavingsCycle.Status.CLOSING)
    amount = money(amount)
    if amount <= 0:
        raise DomainError("INVALID_AMOUNT", "Amount must be more than zero")
    if payment_date > timezone.localdate():
        raise DomainError("FUTURE_DATE", "The payment date cannot be in the future")
    check_evidence(evidence)
    reference_key = Payment.normalize_reference(provider_reference)
    if reference_key:
        duplicate = Payment.objects.filter(
            group=cycle.group, provider=provider, receiving_account=receiving_account,
            reference_key=reference_key, status__in=[Payment.Status.SUBMITTED, Payment.Status.VERIFIED],
        ).exists()
        if duplicate:
            raise Conflict("DUPLICATE_REFERENCE", "A payment with this transaction reference has already been submitted")
    try:
        with transaction.atomic():
            payment = Payment.objects.create(
                group=cycle.group, cycle=cycle, cycle_member=cycle_member, submitted_by=actor,
                provider=provider, provider_reference=provider_reference.strip(), receiving_account=receiving_account,
                amount=amount, payment_date=payment_date, note=note, allocation_intent=allocation_intent or [],
                evidence=evidence,
            )
            record(actor, "payment.submitted", payment, group=cycle.group, request=request, amount=amount)
            events.payment_submitted(payment)
    except IntegrityError:
        raise Conflict("DUPLICATE_REFERENCE", "A payment with this transaction reference has already been submitted")
    return payment


def _lock_payment(group, payment_id) -> Payment:
    payment = (
        Payment.objects.select_for_update()
        .select_related("cycle_member__membership__user", "cycle")
        .filter(group=group, pk=payment_id)
        .first()
    )
    if payment is None:
        raise NotFound("Payment")
    return payment


def _check_reviewer(payment: Payment, reviewer, config: dict) -> None:
    if config.get("allow_self_verification"):
        return
    if reviewer.pk in (payment.submitted_by_id, payment.cycle_member.membership.user_id):
        # Maker-checker: another officer must verify your own payment (SDD 11.4).
        raise Forbidden("You cannot verify your own payment. Ask another officer.", code="SELF_VERIFICATION")


def loan_balances(loan: Loan) -> tuple[Decimal, Decimal]:
    """(outstanding principal, outstanding interest) from the ledger."""
    return (
        ledger.balance(loan.group, ledger.LOANS, loan=loan),
        ledger.balance(loan.group, ledger.INTEREST_RECEIVABLE, loan=loan),
    )


@transaction.atomic
def verify_payment(group, payment_id, reviewer, allocations: list[dict], *, request=None) -> Payment:
    payment = _lock_payment(group, payment_id)
    cycle = lock_cycle(payment.cycle_id)
    require_cycle_status(cycle, SavingsCycle.Status.ACTIVE, SavingsCycle.Status.CLOSING)
    if payment.status != Payment.Status.SUBMITTED:
        raise Conflict("PAYMENT_NOT_PENDING", f"This payment is already {payment.status}")
    _check_reviewer(payment, reviewer, cycle.config)
    if not allocations:
        raise DomainError("ALLOCATION_REQUIRED", "Say how the payment is applied: savings, loan principal or interest")
    total = sum((money(a["amount"]) for a in allocations), ZERO)
    if total != payment.amount:  # BR-010
        raise DomainError(
            "ALLOCATION_MISMATCH", f"Allocations add up to {total}, but the payment is {payment.amount}",
            details={"allocated": str(total), "payment": str(payment.amount)},
        )

    membership = payment.cycle_member.membership
    lines = [ledger.Dr(ledger.CASH, payment.amount)]
    created = []
    applied_to_loan = defaultdict(lambda: {"principal": ZERO, "interest": ZERO})
    for a in allocations:
        amount = money(a["amount"])
        if amount <= 0:
            raise DomainError("INVALID_AMOUNT", "Each allocation must be more than zero")
        kind = a["type"]
        if kind == PaymentAllocation.Type.SAVINGS:
            obligation = ContributionObligation.objects.filter(
                pk=a.get("obligation_id"), cycle_member=payment.cycle_member
            ).first()
            if obligation is None:
                raise DomainError("INVALID_OBLIGATION", "Choose one of this member's savings periods")
            lines.append(ledger.Cr(ledger.MEMBER_SAVINGS, amount, membership=membership))
            created.append(PaymentAllocation(payment=payment, allocation_type=kind, obligation=obligation, amount=amount))
        elif kind in (PaymentAllocation.Type.LOAN_PRINCIPAL, PaymentAllocation.Type.LOAN_INTEREST):
            loan = Loan.objects.filter(pk=a.get("loan_id"), cycle_member__membership=membership).first()
            if loan is None or loan.status != Loan.Status.ACTIVE:
                raise DomainError("INVALID_LOAN", "Choose one of this member's active loans")
            principal_due, interest_due = loan_balances(loan)
            bucket = "principal" if kind == PaymentAllocation.Type.LOAN_PRINCIPAL else "interest"
            applied_to_loan[loan.pk][bucket] += amount
            owed = principal_due if bucket == "principal" else interest_due
            if applied_to_loan[loan.pk][bucket] > owed:
                raise DomainError(
                    "OVERPAYMENT", f"Only {owed} of loan {bucket} is owed; allocate the rest elsewhere",
                    details={"loan_id": str(loan.pk), "owed": str(owed)},
                )
            account = ledger.LOANS if bucket == "principal" else ledger.INTEREST_RECEIVABLE
            lines.append(ledger.Cr(account, amount, membership=membership, loan=loan))
            created.append(PaymentAllocation(payment=payment, allocation_type=kind, loan=loan, amount=amount))
        else:
            raise DomainError("INVALID_ALLOCATION_TYPE", f"Unknown allocation type: {kind}")

    entry = ledger.post(
        group, cycle=cycle, description=f"Payment from {membership.user.full_name} ({payment.provider})",
        source=payment, lines=lines, actor=reviewer, entry_date=payment.payment_date,
    )
    PaymentAllocation.objects.bulk_create(created)
    payment.status = Payment.Status.VERIFIED
    payment.reviewed_by = reviewer
    payment.reviewed_at = timezone.now()
    payment.journal_entry = entry
    payment.save(update_fields=["status", "reviewed_by", "reviewed_at", "journal_entry"])
    PaymentReview.objects.create(payment=payment, reviewer=reviewer, decision="verified")

    from apps.loans.services import settle_if_repaid

    for loan_id in applied_to_loan:
        settle_if_repaid(Loan.objects.get(pk=loan_id))
    record(reviewer, "payment.verified", payment, group=group, request=request, amount=payment.amount,
           allocations=[{"type": c.allocation_type, "amount": c.amount} for c in created])
    events.payment_decided(payment)
    return payment


@transaction.atomic
def reject_payment(group, payment_id, reviewer, reason: str, *, request=None) -> Payment:
    if not reason.strip():
        raise DomainError("REASON_REQUIRED", "Tell the member why the payment was rejected")
    payment = _lock_payment(group, payment_id)
    if payment.status != Payment.Status.SUBMITTED:
        raise Conflict("PAYMENT_NOT_PENDING", f"This payment is already {payment.status}")
    _check_reviewer(payment, reviewer, payment.cycle.config)
    payment.status = Payment.Status.REJECTED
    payment.reviewed_by = reviewer
    payment.reviewed_at = timezone.now()
    payment.save(update_fields=["status", "reviewed_by", "reviewed_at"])
    PaymentReview.objects.create(payment=payment, reviewer=reviewer, decision="rejected", reason=reason)
    record(reviewer, "payment.rejected", payment, group=group, reason=reason, request=request)
    events.payment_decided(payment, reason)
    return payment


@transaction.atomic
def reverse_payment(group, payment_id, actor, reason: str, *, request=None) -> Payment:
    """Correct a wrongly verified payment with a reversing entry. Nothing is deleted (BR-017)."""
    if not reason.strip():
        raise DomainError("REASON_REQUIRED", "Give a reason for the reversal")
    payment = _lock_payment(group, payment_id)
    cycle = lock_cycle(payment.cycle_id)
    require_cycle_status(cycle, SavingsCycle.Status.ACTIVE, SavingsCycle.Status.CLOSING)
    if payment.status != Payment.Status.VERIFIED:
        raise Conflict("PAYMENT_NOT_VERIFIED", "Only verified payments can be reversed")
    from apps.shareouts.models import ShareOutBatch

    if ShareOutBatch.objects.filter(cycle=cycle, status=ShareOutBatch.Status.APPROVED).exists():
        raise Conflict("SHAREOUT_APPROVED", "The share-out is approved; this cycle's payments can no longer be reversed")
    ledger.reverse(payment.journal_entry, actor=actor, reason=reason)
    payment.allocations.update(reversed_at=timezone.now())
    payment.status = Payment.Status.REVERSED
    payment.save(update_fields=["status"])
    PaymentReview.objects.create(payment=payment, reviewer=actor, decision="reversed", reason=reason)
    Loan.objects.filter(allocations__payment=payment, status=Loan.Status.SETTLED).update(
        status=Loan.Status.ACTIVE, settled_at=None
    )
    record(actor, "payment.reversed", payment, group=group, reason=reason, request=request, amount=payment.amount)
    events.payment_decided(payment, reason)
    return payment
