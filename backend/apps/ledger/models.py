from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.common.models import MONEY, AppendOnlyModel, UUIDModel


class LedgerAccount(UUIDModel):
    class Type(models.TextChoices):
        ASSET = "asset"
        LIABILITY = "liability"
        EQUITY = "equity"
        INCOME = "income"
        EXPENSE = "expense"

    group = models.ForeignKey("groups.Group", on_delete=models.PROTECT, related_name="ledger_accounts")
    code = models.CharField(max_length=10)
    name = models.CharField(max_length=100)
    account_type = models.CharField(max_length=20, choices=Type.choices)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["group", "code"], name="uniq_account_code")]
        ordering = ["code"]

    @property
    def debit_normal(self) -> bool:
        return self.account_type in (self.Type.ASSET, self.Type.EXPENSE)


class JournalEntry(AppendOnlyModel):
    """One financial event. Posted entries are never edited; corrections are reversing entries."""

    group = models.ForeignKey("groups.Group", on_delete=models.PROTECT, related_name="journal_entries")
    cycle = models.ForeignKey("cycles.SavingsCycle", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    entry_date = models.DateField()
    description = models.CharField(max_length=255)
    source_type = models.CharField(max_length=40)
    source_id = models.CharField(max_length=64)
    reverses = models.OneToOneField(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="reversed_by"
    )
    reason = models.CharField(max_length=500, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        indexes = [models.Index(fields=["group", "-created_at"]), models.Index(fields=["source_type", "source_id"])]


class JournalLine(AppendOnlyModel):
    entry = models.ForeignKey(JournalEntry, on_delete=models.PROTECT, related_name="lines")
    account = models.ForeignKey(LedgerAccount, on_delete=models.PROTECT, related_name="lines")
    # Sub-ledger dimensions: whose savings, whose loan.
    membership = models.ForeignKey("groups.GroupMembership", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    loan = models.ForeignKey("loans.Loan", null=True, blank=True, on_delete=models.PROTECT, related_name="journal_lines")
    debit = models.DecimalField(**MONEY, default=0)
    credit = models.DecimalField(**MONEY, default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(Q(debit__gt=0, credit=0) | Q(credit__gt=0, debit=0)), name="journal_line_one_sided"
            )
        ]


class Expense(UUIDModel):
    """A group expense paid from group funds (FR-FIN-014)."""

    group = models.ForeignKey("groups.Group", on_delete=models.PROTECT, related_name="expenses")
    cycle = models.ForeignKey("cycles.SavingsCycle", on_delete=models.PROTECT, related_name="expenses")
    amount = models.DecimalField(**MONEY)
    category = models.CharField(max_length=60)
    description = models.CharField(max_length=255)
    expense_date = models.DateField()
    reference = models.CharField(max_length=100, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    journal_entry = models.OneToOneField(JournalEntry, on_delete=models.PROTECT, related_name="+")
