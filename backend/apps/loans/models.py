from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.common.models import MONEY, AppendOnlyModel, UUIDModel


class LoanApplication(UUIDModel):
    """A request to borrow. Approval is not disbursement (SDD Appendix B)."""

    class Status(models.TextChoices):
        SUBMITTED = "submitted"
        APPROVED = "approved"
        REJECTED = "rejected"
        WITHDRAWN = "withdrawn"

    group = models.ForeignKey("groups.Group", on_delete=models.PROTECT, related_name="loan_applications")
    cycle = models.ForeignKey("cycles.SavingsCycle", on_delete=models.PROTECT, related_name="loan_applications")
    cycle_member = models.ForeignKey("cycles.CycleMember", on_delete=models.PROTECT, related_name="loan_applications")
    requested_amount = models.DecimalField(**MONEY)
    term_periods = models.PositiveSmallIntegerField()
    purpose = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.SUBMITTED)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["cycle_member"], condition=Q(status="submitted"), name="uniq_open_application"
            )
        ]


class LoanDecision(AppendOnlyModel):
    """One committee member's decision. Each approver decides once (SDD 7.4)."""

    class Decision(models.TextChoices):
        APPROVE = "approve"
        REJECT = "reject"

    application = models.ForeignKey(LoanApplication, on_delete=models.PROTECT, related_name="decisions")
    approver = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    decision = models.CharField(max_length=10, choices=Decision.choices)
    approved_amount = models.DecimalField(**MONEY, null=True, blank=True)
    reason = models.CharField(max_length=500, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["application", "approver"], name="uniq_loan_decision")]


class Loan(UUIDModel):
    """Approved terms. The receivable exists only from disbursement (BR-019, UC-09)."""

    class Status(models.TextChoices):
        APPROVED_UNDISBURSED = "approved_undisbursed"
        ACTIVE = "active"
        SETTLED = "settled"
        CANCELLED = "cancelled"

    application = models.OneToOneField(LoanApplication, on_delete=models.PROTECT, related_name="loan")
    group = models.ForeignKey("groups.Group", on_delete=models.PROTECT, related_name="loans")
    cycle = models.ForeignKey("cycles.SavingsCycle", on_delete=models.PROTECT, related_name="loans")
    cycle_member = models.ForeignKey("cycles.CycleMember", on_delete=models.PROTECT, related_name="loans")
    principal = models.DecimalField(**MONEY)
    # Terms are fixed at approval and survive later rule changes (BR-025).
    interest_method = models.CharField(max_length=20)
    interest_rate_percent = models.DecimalField(max_digits=5, decimal_places=2)
    term_periods = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=30, choices=Status.choices, default=Status.APPROVED_UNDISBURSED)
    approved_at = models.DateTimeField()
    disbursed_at = models.DateTimeField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True)
    settled_at = models.DateTimeField(null=True, blank=True)
    # Still owed after the cycle's share-out (BR-029); settlement continues outside the cycle.
    carried_forward = models.BooleanField(default=False)

    @property
    def membership(self):
        return self.cycle_member.membership


class LoanDisbursement(UUIDModel):
    """The actual external transfer to the borrower, recorded by the treasurer (FR-LOAN-008)."""

    loan = models.OneToOneField(Loan, on_delete=models.PROTECT, related_name="disbursement")
    amount = models.DecimalField(**MONEY)
    provider = models.CharField(max_length=30)
    reference = models.CharField(max_length=100, blank=True)
    disbursed_on = models.DateField()
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    journal_entry = models.OneToOneField("ledger.JournalEntry", on_delete=models.PROTECT, related_name="+")


class InterestAssessment(UUIDModel):
    """Interest charged on a loan for one period, posted as a receivable."""

    loan = models.ForeignKey(Loan, on_delete=models.PROTECT, related_name="interest_assessments")
    period = models.ForeignKey("cycles.CyclePeriod", on_delete=models.PROTECT, related_name="+")
    method = models.CharField(max_length=20)
    basis_amount = models.DecimalField(**MONEY)
    rate_percent = models.DecimalField(max_digits=5, decimal_places=2)
    amount = models.DecimalField(**MONEY)
    journal_entry = models.OneToOneField(
        "ledger.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        constraints = [models.UniqueConstraint(fields=["loan", "period"], name="uniq_interest_assessment")]
