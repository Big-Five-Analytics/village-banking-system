"""Groups, invitation codes, membership requests, roles and tenant isolation."""

from datetime import timedelta

from django.utils import timezone

from apps.audit.models import AuditLog
from apps.groups.models import InvitationCode, MembershipRequest
from conftest import client_for, make_user


def _invite(world, **extra):
    r = world.c("alice").post(world.url("invitations/"), extra, format="json")
    assert r.status_code == 201, r.data
    return r.data


def test_creating_a_group_requires_a_verified_phone():
    user = make_user("Unverified", verified=False)
    r = client_for(user).post("/api/v1/groups/", {"name": "Tiyende"}, format="json")
    assert r.status_code == 403
    assert r.data["error"]["code"] == "PHONE_NOT_VERIFIED"


def test_founder_becomes_administrator_and_chairperson():
    user = make_user("Founder")
    r = client_for(user).post("/api/v1/groups/", {"name": "Tiyende"}, format="json")
    assert r.status_code == 201
    assert r.data["my_roles"] == ["administrator", "chairperson", "member"]
    assert "manage_invitations" in r.data["my_permissions"]


def test_invitation_code_is_shown_once_and_stored_only_as_a_hash(world):
    data = _invite(world)
    code = data["code"]
    stored = InvitationCode.objects.get(pk=data["id"])
    assert code.replace("-", "") not in stored.code_hash
    listing = world.c("alice").get(world.url("invitations/")).data
    assert "code" not in listing[0]


def test_join_flow_from_code_to_approved_membership(world):
    code = _invite(world)["code"]
    applicant = make_user("Esther Tembo")
    client = client_for(applicant)

    preview = client.post("/api/v1/invitations/validate/", {"code": code.lower()}, format="json")
    assert preview.status_code == 200, preview.data
    assert preview.data["name"] == "Tiyende Pamodzi"
    assert preview.data["joining_conditions"]["summary"]
    assert "members" not in preview.data  # BR-004: no member list before joining

    # Not a member yet: the group itself is invisible.
    assert client.get(world.url()).status_code == 404

    r = client.post(world.url("membership-requests/submit/"), {"code": code, "accept_conditions": True}, format="json")
    assert r.status_code == 201, r.data
    request_id = r.data["id"]
    again = client.post(world.url("membership-requests/submit/"), {"code": code, "accept_conditions": True}, format="json")
    assert again.data["error"]["code"] == "REQUEST_PENDING"

    # A plain member cannot approve requests.
    assert world.c("carol").post(world.url(f"membership-requests/{request_id}/approve/"), {}, format="json").status_code == 403
    ok = world.c("alice").post(world.url(f"membership-requests/{request_id}/approve/"), {}, format="json")
    assert ok.status_code == 200
    assert client.get(world.url()).status_code == 200
    assert AuditLog.objects.filter(action="membership.activated", group=world.group).exists()


def test_rejecting_a_request_needs_a_reason(world):
    code = _invite(world)["code"]
    client = client_for(make_user("Esther"))
    req = client.post(world.url("membership-requests/submit/"), {"code": code, "accept_conditions": True}, format="json").data
    r = world.c("alice").post(world.url(f"membership-requests/{req['id']}/reject/"), {}, format="json")
    assert r.data["error"]["code"] == "REASON_REQUIRED"
    r = world.c("alice").post(world.url(f"membership-requests/{req['id']}/reject/"), {"reason": "Group is full"}, format="json")
    assert r.data["status"] == MembershipRequest.Status.REJECTED


def test_revoked_expired_and_used_up_codes_are_refused(world):
    applicant = client_for(make_user("Esther"))

    revoked = _invite(world)
    world.c("alice").post(world.url(f"invitations/{revoked['id']}/revoke/"))
    r = applicant.post("/api/v1/invitations/validate/", {"code": revoked["code"]}, format="json")
    assert r.data["error"]["code"] == "INVITATION_REVOKED"

    expired = _invite(world, expires_at=(timezone.now() - timedelta(minutes=1)).isoformat())
    r = applicant.post("/api/v1/invitations/validate/", {"code": expired["code"]}, format="json")
    assert r.data["error"]["code"] == "INVITATION_EXPIRED"

    single = _invite(world, usage_limit=1)
    assert applicant.post(world.url("membership-requests/submit/"), {"code": single["code"], "accept_conditions": True}, format="json").status_code == 201
    other = client_for(make_user("Felix"))
    r = other.post(world.url("membership-requests/submit/"), {"code": single["code"], "accept_conditions": True}, format="json")
    assert r.data["error"]["code"] == "INVITATION_USED_UP"

    r = applicant.post("/api/v1/invitations/validate/", {"code": "NOPE-NOPE"}, format="json")
    assert r.data["error"]["code"] == "INVITATION_INVALID"


def test_a_code_for_one_group_cannot_be_used_for_another(world, make_world):
    other = make_world()
    code = _invite(world)["code"]
    client = client_for(make_user("Esther"))
    r = client.post(other.url("membership-requests/submit/"), {"code": code, "accept_conditions": True}, format="json")
    assert r.data["error"]["code"] == "INVITATION_INVALID"


def test_members_of_one_group_cannot_see_another_group(world, make_world):
    other = make_world()
    assert world.c("alice").get(other.url()).status_code == 404
    assert world.c("alice").get(other.curl("payments/")).status_code == 404
    assert world.c("alice").get(other.url("ledger/trial-balance/")).status_code == 404


def test_phone_numbers_are_hidden_from_ordinary_members(world):
    carol_view = world.c("carol").get(world.url("members/")).data
    assert all(m["phone"] is None for m in carol_view)
    admin_view = world.c("alice").get(world.url("members/")).data
    assert all(m["phone"] for m in admin_view)


def test_role_assignment_and_last_administrator_protection(world):
    carol = world.memberships["carol"]
    r = world.c("alice").post(world.url(f"members/{carol.id}/roles/"), {"role": "secretary"}, format="json")
    assert r.status_code == 201
    assert "secretary" in r.data["roles"]
    # Roles can only be managed by administrators.
    assert world.c("bob").post(world.url(f"members/{carol.id}/roles/"), {"role": "auditor"}, format="json").status_code == 403

    alice = world.memberships["alice"]
    r = world.c("alice").delete(world.url(f"members/{alice.id}/roles/administrator/"))
    assert r.data["error"]["code"] == "LAST_ADMINISTRATOR"
    r = world.c("alice").post(world.url("leave/"))
    assert r.data["error"]["code"] == "LAST_ADMINISTRATOR"


def test_removing_a_member_keeps_their_history(world):
    carol = world.memberships["carol"]
    r = world.c("alice").post(world.url(f"members/{carol.id}/remove/"), {"reason": "Moved away"}, format="json")
    assert r.status_code == 204
    carol.refresh_from_db()
    assert carol.status == "removed" and carol.end_reason == "Moved away"
    assert world.c("carol").get(world.url()).status_code == 404
    former = world.c("alice").get(world.url("members/?include_former=true")).data
    assert any(m["membership_id"] == str(carol.id) for m in former)
