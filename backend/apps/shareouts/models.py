from django.conf import settings
from django.db import models

from apps.common.models import MONEY, AppendOnlyModel, UUIDModel


class ShareOutBatch(UUIDModel):
    """One calculated version of a cycle's share-out. Recalculating creates a new version (SDD 7.5)."""

    class Status(models.TextChoices):
        DRAFT = "draft"
        SUPERSEDED = "superseded"
        APPROVED = "approved"

    cycle = models.ForeignKey("cycles.SavingsCycle", on_delete=models.PROTECT, related_name="shareout_batches")
    version = models.PositiveIntegerField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    interest_income = models.DecimalField(**MONEY)
    expenses = models.DecimalField(**MONEY)
    surplus = models.DecimalField(**MONEY)
    surplus_distributed = models.DecimalField(**MONEY)
    surplus_retained = models.DecimalField(**MONEY)
    total_savings = models.DecimalField(**MONEY)
    total_net_payable = models.DecimalField(**MONEY)
    total_residual_debt = models.DecimalField(**MONEY)
    calculation_hash = models.CharField(max_length=64)
    inputs = models.JSONField()
    prepared_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)
    journal_entry = models.OneToOneField("ledger.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["cycle", "version"], name="uniq_shareout_version")]


class ShareOutStatement(UUIDModel):
    """One member's share-out: the explainable working behind their payout (FR-SO-006)."""

    batch = models.ForeignKey(ShareOutBatch, on_delete=models.PROTECT, related_name="statements")
    cycle_member = models.ForeignKey("cycles.CycleMember", on_delete=models.PROTECT, related_name="+")
    membership = models.ForeignKey("groups.GroupMembership", on_delete=models.PROTECT, related_name="+")
    savings = models.DecimalField(**MONEY)
    surplus_share = models.DecimalField(**MONEY)
    gross = models.DecimalField(**MONEY)
    principal_owed = models.DecimalField(**MONEY)
    interest_owed = models.DecimalField(**MONEY)
    interest_offset = models.DecimalField(**MONEY)
    principal_offset = models.DecimalField(**MONEY)
    net_payable = models.DecimalField(**MONEY)
    residual_principal = models.DecimalField(**MONEY)
    residual_interest = models.DecimalField(**MONEY)


class ShareOutApproval(AppendOnlyModel):
    batch = models.ForeignKey(ShareOutBatch, on_delete=models.PROTECT, related_name="approvals")
    approver = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    calculation_hash = models.CharField(max_length=64)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["batch", "approver"], name="uniq_shareout_approval")]


class ShareOutPayment(UUIDModel):
    """The external payout to a member, recorded by an officer and confirmed by the member (FR-SO-010)."""

    statement = models.OneToOneField(ShareOutStatement, on_delete=models.PROTECT, related_name="payment")
    amount = models.DecimalField(**MONEY)
    provider = models.CharField(max_length=30)
    reference = models.CharField(max_length=100, blank=True)
    paid_on = models.DateField()
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    confirmed_at = models.DateTimeField(null=True, blank=True)
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    journal_entry = models.OneToOneField("ledger.JournalEntry", on_delete=models.PROTECT, related_name="+")
