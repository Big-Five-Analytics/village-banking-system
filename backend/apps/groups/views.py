from django.db.models import Prefetch
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.services import record
from apps.common.exceptions import DomainError, NotFound

from . import services
from .models import Group, GroupMembership, InvitationCode, MembershipRequest, Role, RoleAssignment
from .permissions import GroupScopedView, Perm, permissions_for


# --- Serializers ----------------------------------------------------------------------------------

class GroupSerializer(serializers.ModelSerializer):
    class Meta:
        model = Group
        fields = ["id", "name", "description", "currency", "status", "accepting_requests", "created_at"]
        read_only_fields = ["id", "currency", "status", "created_at"]


def group_with_context(membership: GroupMembership) -> dict:
    data = GroupSerializer(membership.group).data
    data["membership_id"] = str(membership.id)
    data["my_roles"] = sorted(membership.roles)
    data["my_permissions"] = sorted(permissions_for(membership))
    return data


def member_data(m: GroupMembership, *, show_contacts: bool) -> dict:
    return {
        "membership_id": str(m.id),
        "user_id": str(m.user_id),
        "full_name": m.user.full_name,
        "phone": m.user.phone if show_contacts else None,
        "roles": sorted(m.roles),
        "status": m.status,
        "joined_at": m.joined_at,
        "left_at": m.left_at,
    }


class InvitationSerializer(serializers.ModelSerializer):
    class Meta:
        model = InvitationCode
        fields = ["id", "hint", "label", "expires_at", "usage_limit", "usage_count", "revoked_at", "created_at"]


class MembershipRequestSerializer(serializers.ModelSerializer):
    applicant_name = serializers.CharField(source="user.full_name", read_only=True)
    group_name = serializers.CharField(source="group.name", read_only=True)

    class Meta:
        model = MembershipRequest
        fields = [
            "id", "group", "group_name", "applicant_name", "status", "message", "rule_version",
            "conditions_accepted_at", "reviewed_at", "decision_reason", "created_at",
        ]


class ReasonInput(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, max_length=500, default="")


# --- Groups ---------------------------------------------------------------------------------------

class GroupListView(APIView):
    class Input(serializers.Serializer):
        name = serializers.CharField(min_length=2, max_length=120)
        description = serializers.CharField(required=False, allow_blank=True, default="")
        currency = serializers.RegexField(r"^[A-Z]{3}$", required=False, default="ZMW")

    def get(self, request):
        memberships = (
            GroupMembership.objects.select_related("group")
            .filter(user=request.user, status=GroupMembership.Status.ACTIVE)
            .order_by("group__name")
        )
        return Response([group_with_context(m) for m in memberships])

    def post(self, request):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        membership = services.create_group(request.user, request=request, **data.validated_data)
        return Response(group_with_context(membership), status=201)


class GroupDetailView(GroupScopedView):
    def get(self, request, group_id):
        return Response(group_with_context(self.membership))

    def patch(self, request, group_id):
        self.require(Perm.MANAGE_GROUP)
        self.require_writable()
        data = GroupSerializer(self.group, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        data.save()
        record(request.user, "group.updated", self.group, group=self.group, request=request, fields=sorted(request.data))
        return Response(group_with_context(self.membership))


# --- Members and roles ----------------------------------------------------------------------------

def _members_queryset(group):
    return (
        GroupMembership.objects.select_related("user")
        .filter(group=group)
        .prefetch_related(Prefetch("role_assignments", queryset=RoleAssignment.objects.filter(revoked_at__isnull=True)))
    )


class MemberListView(GroupScopedView):
    def get(self, request, group_id):
        include_former = request.query_params.get("include_former") == "true" and self.has(Perm.MANAGE_MEMBERS)
        qs = _members_queryset(self.group)
        if not include_former:
            qs = qs.filter(status=GroupMembership.Status.ACTIVE)
        # Phone numbers are personal data: only officers who need them can see them (NFR-006).
        show = self.has(Perm.VIEW_MEMBER_CONTACTS)
        return Response([member_data(m, show_contacts=show) for m in qs.order_by("user__full_name")])


class MemberRolesView(GroupScopedView):
    class Input(serializers.Serializer):
        role = serializers.ChoiceField(choices=[r for r in Role.values if r != Role.MEMBER])

    def post(self, request, group_id, membership_id):
        self.require(Perm.MANAGE_ROLES)
        self.require_writable()
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        membership = _members_queryset(self.group).filter(pk=membership_id).first() or _raise(NotFound("Member"))
        services.assign_role(membership, data.validated_data["role"], request.user, request=request)
        membership = _members_queryset(self.group).get(pk=membership_id)
        return Response(member_data(membership, show_contacts=self.has(Perm.VIEW_MEMBER_CONTACTS)), status=201)

    def delete(self, request, group_id, membership_id, role):
        self.require(Perm.MANAGE_ROLES)
        membership = _members_queryset(self.group).filter(pk=membership_id).first() or _raise(NotFound("Member"))
        services.revoke_role(membership, role, request.user, request=request)
        return Response(status=204)


class RemoveMemberView(GroupScopedView):
    def post(self, request, group_id, membership_id):
        self.require(Perm.MANAGE_MEMBERS)
        data = ReasonInput(data=request.data)
        data.is_valid(raise_exception=True)
        if not data.validated_data["reason"].strip():
            raise DomainError("REASON_REQUIRED", "Give a reason for removing this member")
        membership = (
            GroupMembership.objects.filter(group=self.group, pk=membership_id, status=GroupMembership.Status.ACTIVE).first()
            or _raise(NotFound("Member"))
        )
        services.end_membership(
            membership, request.user, status=GroupMembership.Status.REMOVED, reason=data.validated_data["reason"], request=request
        )
        return Response(status=204)


class LeaveGroupView(GroupScopedView):
    def post(self, request, group_id):
        services.end_membership(self.membership, request.user, status=GroupMembership.Status.LEFT, request=request)
        return Response(status=204)


# --- Invitations ----------------------------------------------------------------------------------

class InvitationListView(GroupScopedView):
    class Input(serializers.Serializer):
        label = serializers.CharField(required=False, allow_blank=True, max_length=100, default="")
        expires_at = serializers.DateTimeField(required=False, allow_null=True, default=None)
        usage_limit = serializers.IntegerField(required=False, allow_null=True, min_value=1, default=None)

    def get(self, request, group_id):
        self.require(Perm.MANAGE_INVITATIONS)
        return Response(InvitationSerializer(self.group.invitations.order_by("-created_at"), many=True).data)

    def post(self, request, group_id):
        self.require(Perm.MANAGE_INVITATIONS)
        self.require_writable()
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        invitation, code = services.generate_invitation(self.group, request.user, request=request, **data.validated_data)
        body = InvitationSerializer(invitation).data
        body["code"] = code  # shown once only
        return Response(body, status=201)


class RevokeInvitationView(GroupScopedView):
    def post(self, request, group_id, invitation_id):
        from django.utils import timezone

        self.require(Perm.MANAGE_INVITATIONS)
        invitation = self.group.invitations.filter(pk=invitation_id).first() or _raise(NotFound("Invitation"))
        if invitation.revoked_at is None:
            invitation.revoked_at = timezone.now()
            invitation.save(update_fields=["revoked_at"])
            record(request.user, "invitation.revoked", invitation, group=self.group, request=request)
        return Response(InvitationSerializer(invitation).data)


class ValidateInvitationView(APIView):
    """Shows only what an applicant needs to decide: no members, balances or chat (BR-004)."""

    throttle_scope = "invitation"

    class Input(serializers.Serializer):
        code = serializers.CharField(max_length=40)

    def post(self, request):
        from apps.cycles.services import current_rule_version, joining_conditions

        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        invitation = services.check_invitation(services.find_invitation(data.validated_data["code"]))
        group = invitation.group
        rules = current_rule_version(group)
        return Response({
            "group_id": str(group.id),
            "name": group.name,
            "description": group.description,
            "currency": group.currency,
            "joining_conditions": joining_conditions(rules),
            "rule_version_id": str(rules.id) if rules else None,
        })


# --- Membership requests --------------------------------------------------------------------------

class SubmitMembershipRequestView(APIView):
    throttle_scope = "invitation"

    class Input(serializers.Serializer):
        code = serializers.CharField(max_length=40)
        accept_conditions = serializers.BooleanField()
        message = serializers.CharField(required=False, allow_blank=True, max_length=500, default="")

    def post(self, request, group_id):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        if not data.validated_data["accept_conditions"]:
            raise DomainError("CONDITIONS_NOT_ACCEPTED", "Read and accept the group's joining conditions to continue")
        req = services.submit_membership_request(
            request.user, group_id, data.validated_data["code"], message=data.validated_data["message"], request=request
        )
        return Response(MembershipRequestSerializer(req).data, status=201)


class GroupMembershipRequestsView(GroupScopedView):
    def get(self, request, group_id):
        self.require(Perm.REVIEW_MEMBERSHIP)
        status = request.query_params.get("status", MembershipRequest.Status.PENDING)
        qs = self.group.membership_requests.select_related("user", "group").filter(status=status).order_by("created_at")
        return Response(MembershipRequestSerializer(qs, many=True).data)


class DecideMembershipRequestView(GroupScopedView):
    decision: str = ""

    def post(self, request, group_id, request_id):
        self.require(Perm.REVIEW_MEMBERSHIP)
        self.require_writable()
        data = ReasonInput(data=request.data)
        data.is_valid(raise_exception=True)
        req = services.decide_membership_request(
            request_id, self.group, request.user,
            approve=self.decision == "approve", reason=data.validated_data["reason"], request=request,
        )
        return Response(MembershipRequestSerializer(req).data)


class MyMembershipRequestsView(APIView):
    def get(self, request):
        qs = MembershipRequest.objects.select_related("group", "user").filter(user=request.user).order_by("-created_at")
        return Response(MembershipRequestSerializer(qs, many=True).data)


class WithdrawMembershipRequestView(APIView):
    def post(self, request, request_id):
        req = MembershipRequest.objects.filter(pk=request_id, user=request.user).first() or _raise(NotFound("Request"))
        if req.status != MembershipRequest.Status.PENDING:
            raise DomainError("REQUEST_NOT_PENDING", f"This request is already {req.status}", status=409)
        req.status = MembershipRequest.Status.WITHDRAWN
        req.save(update_fields=["status"])
        record(request.user, "membership_request.withdrawn", req, group=req.group, request=request)
        return Response(MembershipRequestSerializer(req).data)


def _raise(exc):
    raise exc
