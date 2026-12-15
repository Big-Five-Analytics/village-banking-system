from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.db import models
from django.db.models import Q

from apps.common.models import MONEY, AppendOnlyModel, UUIDModel

# Private storage: files have no public URL and are served only through an authorized view.
private_storage = FileSystemStorage(location=settings.PRIVATE_MEDIA_ROOT, base_url=None)


class Provider(models.TextChoices):
    MTN_MOMO = "mtn_momo", "MTN Mobile Money"
    AIRTEL_MONEY = "airtel_money", "Airtel Money"
    ZAMTEL_KWACHA = "zamtel_kwacha", "Zamtel Kwacha"
    BANK_TRANSFER = "bank_transfer", "Bank transfer"
    CASH = "cash", "Cash"
    OTHER = "other", "Other"


class Payment(UUIDModel):
    """A member's external payment, submitted for verification. Not counted until VERIFIED (BR-011)."""

    class Status(models.TextChoices):
        SUBMITTED = "submitted"
        VERIFIED = "verified"
        REJECTED = "rejected"
        REVERSED = "reversed"

    group = models.ForeignKey("groups.Group", on_delete=models.PROTECT, related_name="payments")
    cycle = models.ForeignKey("cycles.SavingsCycle", on_delete=models.PROTECT, related_name="payments")
    cycle_member = models.ForeignKey("cycles.CycleMember", on_delete=models.PROTECT, related_name="payments")
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    provider = models.CharField(max_length=30, choices=Provider.choices)
    provider_reference = models.CharField(max_length=100, blank=True)
    reference_key = models.CharField(max_length=100, blank=True, editable=False)
    receiving_account = models.CharField(max_length=60, blank=True)
    amount = models.DecimalField(**MONEY)
    payment_date = models.DateField()
    note = models.CharField(max_length=500, blank=True)
    allocation_intent = models.JSONField(default=list)
    evidence = models.FileField(storage=private_storage, upload_to="payment-evidence/%Y/%m/", null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.SUBMITTED)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    journal_entry = models.OneToOneField("ledger.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            # FR-PAY-008: one live record per provider reference and receiving account.
            models.UniqueConstraint(
                fields=["group", "provider", "receiving_account", "reference_key"],
                condition=Q(status__in=["submitted", "verified"]) & ~Q(reference_key=""),
                name="uniq_live_payment_reference",
            )
        ]
        indexes = [models.Index(fields=["group", "status", "-created_at"])]

    @staticmethod
    def normalize_reference(reference: str) -> str:
        return "".join(ch for ch in reference.upper() if ch.isalnum())

    def save(self, *args, **kwargs):
        self.reference_key = self.normalize_reference(self.provider_reference)
        super().save(*args, **kwargs)


class PaymentAllocation(UUIDModel):
    """How a verified payment was applied: savings, loan principal or loan interest (BR-010)."""

    class Type(models.TextChoices):
        SAVINGS = "savings"
        LOAN_PRINCIPAL = "loan_principal"
        LOAN_INTEREST = "loan_interest"

    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="allocations")
    allocation_type = models.CharField(max_length=20, choices=Type.choices)
    obligation = models.ForeignKey(
        "cycles.ContributionObligation", null=True, blank=True, on_delete=models.PROTECT, related_name="allocations"
    )
    loan = models.ForeignKey("loans.Loan", null=True, blank=True, on_delete=models.PROTECT, related_name="allocations")
    amount = models.DecimalField(**MONEY)
    reversed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="allocation_positive")]


class PaymentReview(AppendOnlyModel):
    """Verification, rejection and reversal history (FR-PAY-011)."""

    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="reviews")
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    decision = models.CharField(max_length=20)
    reason = models.CharField(max_length=500, blank=True)
