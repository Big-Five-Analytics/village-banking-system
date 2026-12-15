"""Group-scoped authorization (SDD 4.2, 11.3).

Every group endpoint resolves: authenticated user -> selected group -> active membership -> permission.
A group id in the URL is a selector, never proof of access.
"""

from enum import StrEnum

from rest_framework.views import APIView

from apps.common.exceptions import DomainError, Forbidden, NotFound

from .models import Group, GroupMembership, Role


class Perm(StrEnum):
    MANAGE_GROUP = "manage_group"
    MANAGE_INVITATIONS = "manage_invitations"
    REVIEW_MEMBERSHIP = "review_membership"
    MANAGE_MEMBERS = "manage_members"
    MANAGE_ROLES = "manage_roles"
    MANAGE_RULES = "manage_rules"
    MANAGE_CYCLES = "manage_cycles"
    VERIFY_PAYMENTS = "verify_payments"
    RECORD_DISBURSEMENTS = "record_disbursements"
    RECORD_EXPENSES = "record_expenses"
    ASSESS_INTEREST = "assess_interest"
    REVERSE_TRANSACTIONS = "reverse_transactions"
    PREPARE_SHAREOUT = "prepare_shareout"
    RECORD_SHAREOUT_PAYMENTS = "record_shareout_payments"
    APPROVE_LOANS = "approve_loans"
    APPROVE_SHAREOUT = "approve_shareout"
    VIEW_LEDGER = "view_ledger"
    VIEW_MEMBER_FINANCES = "view_member_finances"
    VIEW_MEMBER_CONTACTS = "view_member_contacts"
    VIEW_AUDIT = "view_audit"
    POST_ANNOUNCEMENTS = "post_announcements"
    MODERATE_CHAT = "moderate_chat"


ROLE_PERMISSIONS: dict[str, frozenset[Perm]] = {
    Role.ADMINISTRATOR: frozenset({
        Perm.MANAGE_GROUP, Perm.MANAGE_INVITATIONS, Perm.REVIEW_MEMBERSHIP, Perm.MANAGE_MEMBERS,
        Perm.MANAGE_ROLES, Perm.MANAGE_RULES, Perm.MANAGE_CYCLES, Perm.VIEW_MEMBER_CONTACTS,
        Perm.POST_ANNOUNCEMENTS, Perm.MODERATE_CHAT,
    }),
    Role.CHAIRPERSON: frozenset({
        Perm.APPROVE_LOANS, Perm.APPROVE_SHAREOUT, Perm.REVIEW_MEMBERSHIP, Perm.VIEW_LEDGER,
        Perm.VIEW_MEMBER_FINANCES, Perm.VIEW_MEMBER_CONTACTS, Perm.POST_ANNOUNCEMENTS, Perm.MODERATE_CHAT,
    }),
    Role.TREASURER: frozenset({
        Perm.VERIFY_PAYMENTS, Perm.RECORD_DISBURSEMENTS, Perm.RECORD_EXPENSES, Perm.ASSESS_INTEREST,
        Perm.REVERSE_TRANSACTIONS, Perm.PREPARE_SHAREOUT, Perm.RECORD_SHAREOUT_PAYMENTS, Perm.VIEW_LEDGER,
        Perm.VIEW_MEMBER_FINANCES,
    }),
    Role.SECRETARY: frozenset({Perm.VIEW_MEMBER_CONTACTS, Perm.POST_ANNOUNCEMENTS, Perm.MODERATE_CHAT}),
    # Auditors read; they never change records.
    Role.AUDITOR: frozenset({Perm.VIEW_LEDGER, Perm.VIEW_MEMBER_FINANCES, Perm.VIEW_AUDIT}),
    Role.MEMBER: frozenset(),
}


def permissions_for(membership: GroupMembership) -> frozenset[Perm]:
    perms: set[Perm] = set()
    for role in membership.roles:
        perms |= ROLE_PERMISSIONS.get(role, frozenset())
    return frozenset(perms)


def members_with(group, perm: Perm) -> list[GroupMembership]:
    """Active memberships whose roles grant perm, e.g. everyone who can verify payments."""
    from django.db.models import Prefetch

    from .models import RoleAssignment

    memberships = (
        GroupMembership.objects.filter(group=group, status=GroupMembership.Status.ACTIVE)
        .select_related("user")
        .prefetch_related(Prefetch("role_assignments", queryset=RoleAssignment.objects.filter(revoked_at__isnull=True)))
    )
    return [m for m in memberships if perm in permissions_for(m)]


class GroupScopedView(APIView):
    """Base view for /groups/{group_id}/... endpoints."""

    group: Group
    membership: GroupMembership
    perms: frozenset[Perm]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)  # authentication, terms, throttling first
        group_id = kwargs.get("group_id")
        membership = (
            GroupMembership.objects.select_related("group")
            .filter(group_id=group_id, user=request.user, status=GroupMembership.Status.ACTIVE)
            .first()
        )
        if membership is None:
            # Same answer for "no such group" and "not a member", so group ids can't be probed.
            raise NotFound("Group")
        self.membership = membership
        self.group = membership.group
        self.perms = permissions_for(membership)

    def has(self, perm: Perm) -> bool:
        return perm in self.perms

    def require(self, perm: Perm) -> None:
        if perm not in self.perms:
            raise Forbidden(f"Your role in this group does not allow: {perm.value.replace('_', ' ')}")

    def require_writable(self) -> None:
        if self.group.status != Group.Status.ACTIVE:
            raise DomainError("GROUP_NOT_ACTIVE", f"This group is {self.group.status}; changes are not allowed", status=403)
