import secrets

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from apps.audit.services import record
from apps.common.exceptions import Conflict, DomainError, NotFound
from apps.common.realtime import publish, revoke_channel
from apps.notifications import events

from .models import Group, GroupMembership, InvitationCode, MembershipRequest, Role, RoleAssignment

_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I, easier to read out at a meeting


def require_verified_phone(user) -> None:
    if settings.REQUIRE_VERIFIED_PHONE and not user.phone_verified:
        raise DomainError("PHONE_NOT_VERIFIED", "Verify your phone number first", status=403)


def _normalize_code(code: str) -> str:
    return "".join(ch for ch in code.upper() if ch.isalnum())


def hash_invitation_code(code: str) -> str:
    return salted_hmac("villagecycle.groups.invitation", _normalize_code(code), algorithm="sha256").hexdigest()


@transaction.atomic
def create_group(user, *, name: str, description: str = "", currency: str = "ZMW", request=None) -> GroupMembership:
    require_verified_phone(user)
    group = Group.objects.create(name=name, description=description, currency=currency, created_by=user)
    membership = GroupMembership.objects.create(group=group, user=user)
    # The founder administers the group and chairs it until they delegate those roles.
    for role in (Role.ADMINISTRATOR, Role.CHAIRPERSON):
        RoleAssignment.objects.create(membership=membership, role=role, assigned_by=user)
    record(user, "group.created", group, group=group, request=request, name=name)
    return membership


def generate_invitation(group, actor, *, expires_at=None, usage_limit=None, label="", request=None):
    """Return (invitation, raw_code). The raw code is not stored and cannot be shown again."""
    raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(10))
    code = f"{raw[:5]}-{raw[5:]}"
    invitation = InvitationCode.objects.create(
        group=group,
        code_hash=hash_invitation_code(code),
        hint=raw[-4:],
        label=label,
        expires_at=expires_at,
        usage_limit=usage_limit,
        created_by=actor,
    )
    record(actor, "invitation.created", invitation, group=group, request=request, expires_at=expires_at, usage_limit=usage_limit)
    return invitation, code


def check_invitation(invitation: InvitationCode | None) -> InvitationCode:
    if invitation is None:
        raise DomainError("INVITATION_INVALID", "This invitation code is not valid")
    if invitation.revoked_at is not None:
        raise DomainError("INVITATION_REVOKED", "This invitation code has been withdrawn. Ask the group for a new one.")
    if invitation.expires_at is not None and invitation.expires_at <= timezone.now():
        raise DomainError("INVITATION_EXPIRED", "This invitation code has expired. Ask the group for a new one.")
    if invitation.usage_limit is not None and invitation.usage_count >= invitation.usage_limit:
        raise DomainError("INVITATION_USED_UP", "This invitation code has been used the maximum number of times")
    group = invitation.group
    if group.status != Group.Status.ACTIVE or not group.accepting_requests:
        raise DomainError("GROUP_NOT_ACCEPTING", "This group is not accepting new members right now")
    return invitation


def find_invitation(code: str) -> InvitationCode | None:
    return InvitationCode.objects.select_related("group").filter(code_hash=hash_invitation_code(code)).first()


@transaction.atomic
def submit_membership_request(user, group_id, code: str, *, message: str = "", request=None) -> MembershipRequest:
    from apps.cycles.services import current_rule_version

    require_verified_phone(user)
    invitation = (
        InvitationCode.objects.select_for_update()
        .select_related("group")
        .filter(code_hash=hash_invitation_code(code), group_id=group_id)
        .first()
    )
    check_invitation(invitation)
    group = invitation.group
    if GroupMembership.objects.filter(group=group, user=user, status__in=["active", "suspended"]).exists():
        raise Conflict("ALREADY_MEMBER", "You are already a member of this group")
    if MembershipRequest.objects.filter(group=group, user=user, status=MembershipRequest.Status.PENDING).exists():
        raise Conflict("REQUEST_PENDING", "You already have a pending request for this group")
    invitation.usage_count += 1
    invitation.save(update_fields=["usage_count"])
    membership_request = MembershipRequest.objects.create(
        group=group,
        user=user,
        invitation=invitation,
        message=message,
        rule_version=current_rule_version(group),
        conditions_accepted_at=timezone.now(),
    )
    record(user, "membership_request.submitted", membership_request, group=group, request=request)
    events.membership_request_submitted(membership_request)
    return membership_request


@transaction.atomic
def decide_membership_request(req_id, group, actor, *, approve: bool, reason: str = "", request=None) -> MembershipRequest:
    req = MembershipRequest.objects.select_for_update().filter(pk=req_id, group=group).first()
    if req is None:
        raise NotFound("Membership request")
    if req.status != MembershipRequest.Status.PENDING:
        raise Conflict("REQUEST_NOT_PENDING", f"This request is already {req.status}")
    if not approve and not reason.strip():
        raise DomainError("REASON_REQUIRED", "Give a reason for rejecting the request")
    req.status = MembershipRequest.Status.APPROVED if approve else MembershipRequest.Status.REJECTED
    req.reviewed_by = actor
    req.reviewed_at = timezone.now()
    req.decision_reason = reason
    req.save()
    if approve:
        if GroupMembership.objects.filter(group=group, user=req.user, status__in=["active", "suspended"]).exists():
            raise Conflict("ALREADY_MEMBER", "This person is already a member")
        membership = GroupMembership.objects.create(group=group, user=req.user)
        record(actor, "membership.activated", membership, group=group, request=request, via_request=str(req.id))
    record(actor, f"membership_request.{req.status}", req, group=group, reason=reason, request=request)
    events.membership_request_decided(req)
    return req


def _active_admin_count(group, exclude_membership=None) -> int:
    qs = RoleAssignment.objects.filter(
        membership__group=group,
        membership__status=GroupMembership.Status.ACTIVE,
        role=Role.ADMINISTRATOR,
        revoked_at__isnull=True,
    )
    if exclude_membership is not None:
        qs = qs.exclude(membership=exclude_membership)
    return qs.count()


@transaction.atomic
def assign_role(membership, role: str, actor, *, request=None) -> RoleAssignment:
    if role == Role.MEMBER:
        raise DomainError("INVALID_ROLE", "Every member already has the member role")
    if membership.status != GroupMembership.Status.ACTIVE:
        raise DomainError("MEMBERSHIP_NOT_ACTIVE", "Roles can only be given to active members")
    if RoleAssignment.objects.filter(membership=membership, role=role, revoked_at__isnull=True).exists():
        raise Conflict("ROLE_ALREADY_HELD", f"This member is already {role}")
    assignment = RoleAssignment.objects.create(membership=membership, role=role, assigned_by=actor)
    record(actor, "role.assigned", assignment, group=membership.group, request=request, role=role, membership=str(membership.id))
    return assignment


@transaction.atomic
def revoke_role(membership, role: str, actor, *, request=None) -> None:
    assignment = RoleAssignment.objects.filter(membership=membership, role=role, revoked_at__isnull=True).first()
    if assignment is None:
        raise NotFound("Role assignment")
    if role == Role.ADMINISTRATOR and _active_admin_count(membership.group, exclude_membership=membership) == 0:
        raise DomainError("LAST_ADMINISTRATOR", "A group must always have an administrator. Appoint another first.")
    assignment.revoked_at = timezone.now()
    assignment.revoked_by = actor
    assignment.save(update_fields=["revoked_at", "revoked_by"])
    record(actor, "role.revoked", assignment, group=membership.group, request=request, role=role, membership=str(membership.id))


@transaction.atomic
def end_membership(membership, actor, *, status: str, reason: str = "", request=None) -> None:
    from apps.loans.services import member_has_open_loans

    if Role.ADMINISTRATOR in membership.roles and _active_admin_count(membership.group, exclude_membership=membership) == 0:
        raise DomainError("LAST_ADMINISTRATOR", "A group must always have an administrator. Appoint another first.")
    if member_has_open_loans(membership):
        # SRS OD-12 (member exit during a cycle) is still open; until it is decided, settle loans first.
        raise DomainError("OPEN_LOAN", "This member has an open loan or loan application. Settle it first.")
    membership.status = status
    membership.left_at = timezone.now()
    membership.end_reason = reason
    membership.save(update_fields=["status", "left_at", "end_reason"])
    record(actor, f"membership.{status}", membership, group=membership.group, reason=reason, request=request)
    events.membership_ended(membership, reason)
    # Close the member's open chat sockets: access ends with the membership (FR-CHAT-006).
    publish(revoke_channel(membership.group_id, membership.user_id), "access.revoked", {})
