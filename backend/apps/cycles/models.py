from django.conf import settings
from django.db import models

from apps.common.models import MONEY, AppendOnlyModel, UUIDModel


class GroupRuleVersion(UUIDModel):
    """A snapshot of a group's financial and operating rules. Immutable once published."""

    class Status(models.TextChoices):
        DRAFT = "draft"
        PUBLISHED = "published"

    group = models.ForeignKey("groups.Group", on_delete=models.PROTECT, related_name="rule_versions")
    version_number = models.PositiveIntegerField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    configuration = models.JSONField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["group", "version_number"], name="uniq_rule_version")]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            stored = GroupRuleVersion.objects.only("status", "configuration").get(pk=self.pk)
            if stored.status == self.Status.PUBLISHED:
                raise ValueError("Published rule versions are immutable; create a new version instead")
        super().save(*args, **kwargs)


class SavingsCycle(UUIDModel):
    class Status(models.TextChoices):
        DRAFT = "draft"
        ACTIVE = "active"
        CLOSING = "closing"
        COMPLETED = "completed"
        CANCELLED = "cancelled"

    group = models.ForeignKey("groups.Group", on_delete=models.PROTECT, related_name="cycles")
    rule_version = models.ForeignKey(GroupRuleVersion, on_delete=models.PROTECT, related_name="cycles")
    name = models.CharField(max_length=120)
    start_date = models.DateField()
    end_date = models.DateField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    activated_at = models.DateTimeField(null=True, blank=True)
    closing_started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    @property
    def config(self) -> dict:
        return self.rule_version.configuration


class CyclePeriod(UUIDModel):
    class Status(models.TextChoices):
        OPEN = "open"
        CLOSED = "closed"

    cycle = models.ForeignKey(SavingsCycle, on_delete=models.PROTECT, related_name="periods")
    number = models.PositiveSmallIntegerField()
    start_date = models.DateField()
    end_date = models.DateField()
    declaration_deadline = models.DateField()
    due_date = models.DateField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["number"]
        constraints = [models.UniqueConstraint(fields=["cycle", "number"], name="uniq_period_number")]


class CycleMember(UUIDModel):
    """A member's participation in one cycle, with their acceptance of its rules (FR-CYC-010)."""

    class Status(models.TextChoices):
        ACTIVE = "active"
        EXITED = "exited"

    cycle = models.ForeignKey(SavingsCycle, on_delete=models.PROTECT, related_name="members")
    membership = models.ForeignKey("groups.GroupMembership", on_delete=models.PROTECT, related_name="cycle_memberships")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    rules_accepted_at = models.DateTimeField()
    rules_hash = models.CharField(max_length=64)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["cycle", "membership"], name="uniq_cycle_member")]


class MemberPeriodDeclaration(UUIDModel):
    """A member's stated intention for a period. It never moves money (BR-009)."""

    cycle_member = models.ForeignKey(CycleMember, on_delete=models.PROTECT, related_name="declarations")
    period = models.ForeignKey(CyclePeriod, on_delete=models.PROTECT, related_name="declarations")
    declared_savings = models.DecimalField(**MONEY)
    requested_borrowing = models.DecimalField(**MONEY)
    planned_principal = models.DecimalField(**MONEY)
    planned_interest = models.DecimalField(**MONEY)
    revision = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["cycle_member", "period"], name="uniq_current_declaration")]


class DeclarationRevision(AppendOnlyModel):
    """Every submitted version of a declaration, kept for history (FR-CYC-013)."""

    declaration = models.ForeignKey(MemberPeriodDeclaration, on_delete=models.PROTECT, related_name="revisions")
    revision = models.PositiveIntegerField()
    declared_savings = models.DecimalField(**MONEY)
    requested_borrowing = models.DecimalField(**MONEY)
    planned_principal = models.DecimalField(**MONEY)
    planned_interest = models.DecimalField(**MONEY)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")


class ContributionObligation(UUIDModel):
    """Savings due from a cycle member for a period. Paid through verified payment allocations."""

    cycle_member = models.ForeignKey(CycleMember, on_delete=models.PROTECT, related_name="obligations")
    period = models.ForeignKey(CyclePeriod, on_delete=models.PROTECT, related_name="obligations")
    amount_due = models.DecimalField(**MONEY)
    due_date = models.DateField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["cycle_member", "period"], name="uniq_obligation")]
