from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.common.models import UUIDModel


class Group(UUIDModel):
    """A savings group: the tenant boundary for members, money records and chat."""

    class Status(models.TextChoices):
        ACTIVE = "active"
        SUSPENDED = "suspended"
        CLOSED = "closed"
        ARCHIVED = "archived"

    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    currency = models.CharField(max_length=3, default="ZMW")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    accepting_requests = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    def __str__(self):
        return self.name


class Role(models.TextChoices):
    ADMINISTRATOR = "administrator"
    CHAIRPERSON = "chairperson"
    TREASURER = "treasurer"
    SECRETARY = "secretary"
    AUDITOR = "auditor"
    MEMBER = "member"


class GroupMembership(UUIDModel):
    """A user's participation in one group. History is kept when they leave (FR-GRP-013)."""

    class Status(models.TextChoices):
        ACTIVE = "active"
        SUSPENDED = "suspended"
        LEFT = "left"
        REMOVED = "removed"

    group = models.ForeignKey(Group, on_delete=models.PROTECT, related_name="memberships")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="memberships")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    joined_at = models.DateTimeField(auto_now_add=True)
    left_at = models.DateTimeField(null=True, blank=True)
    end_reason = models.CharField(max_length=500, blank=True)

    class Meta:
        constraints = [
            # BR-006: one current membership per person per group; ended ones stay as history.
            models.UniqueConstraint(
                fields=["group", "user"],
                condition=Q(status__in=["active", "suspended"]),
                name="uniq_current_membership",
            )
        ]
        indexes = [models.Index(fields=["group", "status"])]

    @property
    def roles(self) -> set[str]:
        if not hasattr(self, "_roles_cache"):
            self._roles_cache = {Role.MEMBER} | set(
                self.role_assignments.filter(revoked_at__isnull=True).values_list("role", flat=True)
            )
        return self._roles_cache


class RoleAssignment(UUIDModel):
    """A group role held through a membership. Revocation is recorded, not deleted (FR-RBAC-005)."""

    membership = models.ForeignKey(GroupMembership, on_delete=models.PROTECT, related_name="role_assignments")
    role = models.CharField(max_length=20, choices=Role.choices)
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["membership", "role"], condition=Q(revoked_at__isnull=True), name="uniq_active_role"
            )
        ]


class InvitationCode(UUIDModel):
    """Only an HMAC of the code is stored; the code itself is shown once, when it is created."""

    group = models.ForeignKey(Group, on_delete=models.PROTECT, related_name="invitations")
    code_hash = models.CharField(max_length=64, unique=True)
    hint = models.CharField(max_length=4, help_text="Last characters of the code, to tell codes apart")
    label = models.CharField(max_length=100, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    usage_limit = models.PositiveIntegerField(null=True, blank=True)
    usage_count = models.PositiveIntegerField(default=0)
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")


class MembershipRequest(UUIDModel):
    class Status(models.TextChoices):
        PENDING = "pending"
        APPROVED = "approved"
        REJECTED = "rejected"
        WITHDRAWN = "withdrawn"

    group = models.ForeignKey(Group, on_delete=models.PROTECT, related_name="membership_requests")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="membership_requests")
    invitation = models.ForeignKey(InvitationCode, on_delete=models.PROTECT, related_name="requests")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    message = models.CharField(max_length=500, blank=True)
    # The joining conditions (group rule version) the applicant saw and accepted.
    rule_version = models.ForeignKey(
        "cycles.GroupRuleVersion", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    conditions_accepted_at = models.DateTimeField()
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    decision_reason = models.CharField(max_length=500, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["group", "user"], condition=Q(status="pending"), name="uniq_pending_request"
            )
        ]
