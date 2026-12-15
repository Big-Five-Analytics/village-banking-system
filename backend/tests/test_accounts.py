"""Registration, phone verification, login, password reset, sessions and legal acceptance."""

import re

from django.utils import timezone

from apps.accounts import sms
from apps.accounts.models import User
from apps.accounts.phone import normalize_phone
from apps.compliance.models import LegalDocument
from conftest import client_for, make_user

PASSWORD = "Sav1ngs-Group!"


def _doc_ids(api):
    return [d["id"] for d in api.get("/api/v1/legal/current/").data]


def _last_code():
    return re.search(r"\b(\d{6})\b", sms.outbox[-1][1]).group(1)


def test_phone_numbers_are_normalized_to_e164():
    assert normalize_phone("0971 234 567") == "+260971234567"
    assert normalize_phone("260971234567") == "+260971234567"
    assert normalize_phone("+260971234567") == "+260971234567"
    assert normalize_phone("12345") is None


def test_register_requires_accepting_current_documents(api):
    r = api.post("/api/v1/auth/register/", {
        "full_name": "Ruth Zulu", "phone": "0971234567", "password": PASSWORD, "accepted_document_ids": [],
    }, format="json")
    assert r.status_code == 400
    assert r.data["error"]["code"] == "VALIDATION_ERROR"
    assert r.data["error"]["request_id"]


def test_register_then_verify_phone(api):
    r = api.post("/api/v1/auth/register/", {
        "full_name": "Ruth Zulu", "phone": "0971234567", "password": PASSWORD, "accepted_document_ids": _doc_ids(api),
    }, format="json")
    assert r.status_code == 201, r.data
    assert r.data["phone"] == "+260971234567"
    assert r.data["phone_verified"] is False
    assert sms.outbox[-1][0] == "+260971234567"

    r = api.post("/api/v1/auth/phone/verify/", {"code": _last_code()}, format="json")
    assert r.status_code == 200, r.data
    assert r.data["phone_verified"] is True


def test_duplicate_phone_is_refused(api):
    make_user("Existing")
    phone = User.objects.get().phone
    r = api.post("/api/v1/auth/register/", {
        "full_name": "Someone", "phone": phone, "password": PASSWORD, "accepted_document_ids": _doc_ids(api),
    }, format="json")
    assert r.status_code == 409
    assert r.data["error"]["code"] == "PHONE_ALREADY_REGISTERED"


def test_wrong_codes_count_toward_the_attempt_limit(api):
    api.post("/api/v1/auth/register/", {
        "full_name": "Ruth Zulu", "phone": "0971234567", "password": PASSWORD, "accepted_document_ids": _doc_ids(api),
    }, format="json")
    good = _last_code()
    bad = "000000" if good != "000000" else "111111"
    for _ in range(5):
        assert api.post("/api/v1/auth/phone/verify/", {"code": bad}, format="json").status_code == 400
    # After five wrong guesses even the right code no longer works.
    r = api.post("/api/v1/auth/phone/verify/", {"code": good}, format="json")
    assert r.data["error"]["code"] == "INVALID_CODE"


def test_login_failure_uses_the_error_contract(api):
    user = make_user("Ruth")
    r = api.post("/api/v1/auth/login/", {"phone": user.phone, "password": "wrong"}, format="json")
    assert r.status_code == 401
    assert set(r.data["error"]) == {"code", "message", "request_id", "details"}
    assert r.data["error"]["code"] == "INVALID_CREDENTIALS"
    ok = api.post("/api/v1/auth/login/", {"phone": user.phone, "password": PASSWORD}, format="json")
    assert ok.status_code == 200


def test_suspended_account_cannot_log_in(api):
    user = make_user("Ruth")
    user.status = User.Status.SUSPENDED
    user.save()
    r = api.post("/api/v1/auth/login/", {"phone": user.phone, "password": PASSWORD}, format="json")
    assert r.data["error"]["code"] == "ACCOUNT_SUSPENDED"


def test_password_reset_does_not_reveal_whether_a_number_is_registered(api):
    r = api.post("/api/v1/auth/password-reset/request/", {"phone": "0979999999"}, format="json")
    assert r.status_code == 202
    assert sms.outbox == []

    user = make_user("Ruth")
    r = api.post("/api/v1/auth/password-reset/request/", {"phone": user.phone}, format="json")
    assert r.status_code == 202
    assert len(sms.outbox) == 1


def test_password_reset_signs_out_existing_sessions(api):
    user = make_user("Ruth")
    old_session = client_for(user)
    assert old_session.get("/api/v1/users/me/").status_code == 200

    api.post("/api/v1/auth/password-reset/request/", {"phone": user.phone}, format="json")
    r = api.post("/api/v1/auth/password-reset/confirm/", {
        "phone": user.phone, "code": _last_code(), "new_password": "N3w-strong-pass",
    }, format="json")
    assert r.status_code == 204, r.data
    assert old_session.get("/api/v1/users/me/").status_code == 403
    assert api.post("/api/v1/auth/login/", {"phone": user.phone, "password": "N3w-strong-pass"}, format="json").status_code == 200


def test_logout_everywhere_ends_other_sessions():
    user = make_user("Ruth")
    phone, laptop = client_for(user), client_for(user)
    assert phone.post("/api/v1/auth/logout-everywhere/").status_code == 204
    assert laptop.get("/api/v1/users/me/").status_code == 403


def test_new_terms_must_be_accepted_before_using_the_api():
    user = make_user("Ruth")
    client = client_for(user)
    assert client.get("/api/v1/groups/").status_code == 200

    new_terms = LegalDocument.objects.create(
        doc_type="platform_terms", version="1.0", title="Terms", body="Reviewed terms",
        status="published", published_at=timezone.now(),
    )
    r = client.get("/api/v1/groups/")
    assert r.status_code == 403
    assert r.data["error"]["code"] == "TERMS_ACCEPTANCE_REQUIRED"
    # Profile stays reachable so the app can show what to accept.
    assert client.get("/api/v1/users/me/").status_code == 200

    pending = [d for d in client.get("/api/v1/legal/current/").data if not d["accepted"]]
    assert [d["id"] for d in pending] == [str(new_terms.id)]
    assert client.post("/api/v1/legal/accept/", {"document_ids": [str(new_terms.id)]}, format="json").status_code == 200
    assert client.get("/api/v1/groups/").status_code == 200


def test_published_legal_text_cannot_be_edited():
    doc = LegalDocument.objects.filter(status="published").first()
    doc.body = "changed"
    try:
        doc.save()
        raised = False
    except ValueError:
        raised = True
    assert raised
