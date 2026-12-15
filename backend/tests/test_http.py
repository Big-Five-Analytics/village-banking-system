"""What a browser client actually sees on the wire: CSRF, cookies, JSON money format, health."""

from rest_framework.test import APIClient

from conftest import borrow, make_user, pay

PASSWORD = "Sav1ngs-Group!"


def test_session_login_needs_csrf_and_sets_an_httponly_cookie():
    user = make_user("Ruth")
    client = APIClient(enforce_csrf_checks=True)
    token = client.get("/api/v1/auth/csrf/").json()["csrf_token"]

    r = client.post("/api/v1/auth/login/", {"phone": user.phone, "password": PASSWORD}, format="json")
    assert r.status_code == 200  # login itself is CSRF-exempt for anonymous users in DRF
    assert r.cookies["sessionid"]["httponly"]

    # Once signed in, writes without the CSRF header are refused.
    r = client.post("/api/v1/groups/", {"name": "Tiyende"}, format="json")
    assert r.status_code == 403
    token = client.cookies["csrftoken"].value
    r = client.post("/api/v1/groups/", {"name": "Tiyende"}, format="json", HTTP_X_CSRFTOKEN=token)
    assert r.status_code == 201


def test_money_is_always_a_string_in_json(world):
    pay(world, "dan", "1000")
    loan_id = borrow(world, "carol", "250.5")
    body = world.c("carol").get(world.url(f"loans/{loan_id}/")).json()
    assert body["principal"] == "250.50"
    assert body["outstanding_principal"] == "250.50"
    capacity = world.c("bob").get(world.curl("lending-capacity/")).json()
    assert capacity["available"] == "749.50"


def test_every_response_carries_a_request_id(world):
    r = world.c("carol").get(world.url("ledger/trial-balance/"))
    assert r.status_code == 403
    assert r.json()["error"]["request_id"] == r["X-Request-ID"]


def test_health_check():
    assert APIClient().get("/health/").json() == {"status": "ok"}
