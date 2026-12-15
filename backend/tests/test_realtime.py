"""WebSocket delivery: authentication, live chat events, revocation and live notifications.

These use a real transaction-per-statement database (transactional_db) so that publish-after-commit fires.
"""

import pytest
from asgiref.sync import async_to_sync
from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator

from config.asgi import application
from conftest import build_world, client_for, make_user

pytestmark = pytest.mark.django_db(transaction=True)

ORIGIN = (b"origin", b"http://localhost")


def _headers(client):
    return [ORIGIN, (b"cookie", f"sessionid={client.cookies['sessionid'].value}".encode())]


def _chat(world, who):
    return WebsocketCommunicator(application, f"/ws/groups/{world.group.id}/chat/", headers=_headers(world.c(who)))


def _world():
    """A group whose members' signed-in test clients exist before any async code runs."""
    world = build_world()
    for name in world.users:
        world.c(name)
    return world


def run(coro_fn):
    async_to_sync(coro_fn)()


def call(fn):
    """Run synchronous test-client calls from inside the async scenario."""
    return database_sync_to_async(fn)()


def test_anonymous_and_outsiders_are_refused():
    world = _world()
    outsider = client_for(make_user("Outsider"))

    async def scenario():
        anon = WebsocketCommunicator(application, f"/ws/groups/{world.group.id}/chat/", headers=[ORIGIN])
        assert await anon.connect() == (False, 4401)
        stranger = WebsocketCommunicator(application, f"/ws/groups/{world.group.id}/chat/", headers=_headers(outsider))
        assert await stranger.connect() == (False, 4403)
        # A page on another website cannot open a socket with the member's cookie.
        evil = WebsocketCommunicator(application, f"/ws/groups/{world.group.id}/chat/",
                                     headers=[(b"origin", b"https://evil.example"), _headers(world.c("carol"))[1]])
        connected, _ = await evil.connect()
        assert not connected

    run(scenario)


def test_messages_are_delivered_live_to_connected_members():
    world = _world()

    async def scenario():
        dan = _chat(world, "dan")
        assert (await dan.connect())[0]
        assert (await dan.receive_json_from())["type"] == "ready"
        carol = _chat(world, "carol")
        assert (await carol.connect())[0]
        await carol.receive_json_from()

        # Sent over the socket: the sender gets an ack, everyone (sender included) gets the event.
        await carol.send_json_to({"type": "message.send", "content": "Muli bwanji?", "client_id": "c-1"})
        events = [await carol.receive_json_from(), await carol.receive_json_from()]
        assert {e["type"] for e in events} == {"message.ack", "message.created"}
        received = await dan.receive_json_from()
        assert received["type"] == "message.created"
        assert received["message"]["content"] == "Muli bwanji?"

        # Sent over REST (the polling fallback): socket clients still get it live.
        await call(lambda: world.c("alice").post(world.url("chat/messages/"), {"content": "Bwino!"}, format="json"))
        assert (await dan.receive_json_from())["message"]["content"] == "Bwino!"

        await dan.send_json_to({"type": "message.send", "content": "   "})
        error = await dan.receive_json_from()
        assert error == {"type": "error", "code": "EMPTY_MESSAGE", "message": "Type a message first", "client_id": None}
        await dan.disconnect()
        await carol.disconnect()

    run(scenario)


def test_removed_member_is_disconnected_immediately():
    world = _world()
    carol_membership = world.memberships["carol"]

    async def scenario():
        carol = _chat(world, "carol")
        assert (await carol.connect())[0]
        await carol.receive_json_from()
        await call(lambda: world.c("alice").post(
            world.url(f"members/{carol_membership.id}/remove/"), {"reason": "Left the group"}, format="json"))
        assert (await carol.receive_json_from())["type"] == "access.revoked"
        assert (await carol.receive_output())["type"] == "websocket.close"

    run(scenario)


def test_logout_everywhere_closes_open_sockets():
    world = _world()

    async def scenario():
        carol = _chat(world, "carol")
        assert (await carol.connect())[0]
        await carol.receive_json_from()
        await call(lambda: world.c("carol").post("/api/v1/auth/logout-everywhere/"))
        assert (await carol.receive_json_from())["type"] == "session.revoked"

    run(scenario)


def test_notifications_arrive_live():
    world = _world()
    from conftest import pay

    async def scenario():
        sock = WebsocketCommunicator(application, "/ws/notifications/", headers=_headers(world.c("carol")))
        assert (await sock.connect())[0]
        assert await sock.receive_json_from() == {"type": "unread_count", "unread_count": 0}
        await call(lambda: pay(world, "carol", "150"))
        event = await sock.receive_json_from()
        assert event["type"] == "notification"
        assert event["notification"]["title"] == "Your payment of K150.00 was verified"
        assert event["unread_count"] == 1
        await sock.disconnect()

    run(scenario)
