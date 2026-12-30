"""An idle connection that the network dropped without a word (FR-021, SC-009; research note,
finding 1). After it, the next call to that host fails or recovers inside its time limit, and
never hangs. One test for each outbound client; the socket's clients and Graph's join in their
own phases.

The tests that wait out the real time limits are marked `trials`: the commit hook leaves them
out, and CI runs them natively on Linux, macOS and Windows (scripts/ci/platforms.sh).
"""

import asyncio
import socket
import sys
import time
from typing import Any, cast

import pytest
import requests
from aiohttp import ClientError
from microsoft_agents.activity import Activity
from microsoft_agents.hosting.core.authorization import ClaimsIdentity
from microsoft_agents.hosting.core.turn_context import TurnContext

from tests.standins.reply_service import serve_replies
from tests.standins.silent_proxy import serve_proxy
from vy_agent.observability.counts import Counts
from vy_agent.observability.logging import Events
from vy_agent.outbound import reply as reply_module
from vy_agent.outbound import sign_in as sign_in_module
from vy_agent.outbound.hosts import CallGuard, HostSet, Token, reply_hosts
from vy_agent.outbound.reply import ReplyClients, _socket_with_keepalive  # pyright: ignore[reportPrivateUsage]  # the socket under test
from vy_agent.outbound.sign_in import BOT_SCOPE, GRAPH_SCOPE, SignIn, SignInSession, _Adapter  # pyright: ignore[reportPrivateUsage]  # the adapter under test
from vy_agent.settings import Settings

CHAT = "19:0123456789abcdef0123456789abcdef@thread.v2"
# The SDK's adapter passes its claims and its turn; the factory reads neither.
NO_CLAIMS = cast(ClaimsIdentity, None)
NO_CONTEXT = cast(TurnContext, None)
LIMIT_SECONDS = 10.0  # SC-009


def _guard() -> CallGuard:
    return CallGuard(counts=Counts(strict=True), events=Events())


# --- the reply client: a connection kept between turns


async def _reply_after_a_silent_drop() -> float:
    """Sends, lets the network drop the idle connection, and sends again. Returns how long the
    call on the dead connection took to fail; a third call must then get through."""
    hosts = reply_hosts(Settings(_env_file=None))  # pyright: ignore[reportCallIssue]  # pydantic-settings' own argument
    clients = ReplyClients(sign_in=None, guard=_guard(), hosts=hosts, local_mode=True)

    async def turn(url: str) -> str | None:
        client = await clients.create_connector_client(None, NO_CLAIMS, url, "audience")
        try:
            sent = await client.conversations.send_to_conversation(
                CHAT, Activity(type="message", text="hi")
            )
            return sent.id
        finally:
            await client.close()

    async with serve_replies() as service, serve_proxy(service.port) as proxy:
        url = f"http://127.0.0.1:{proxy.port}/"
        assert await turn(url) == "reply-1"
        proxy.silence_existing()
        started = time.monotonic()
        with pytest.raises((ClientError, TimeoutError)):
            await turn(url)
        took = time.monotonic() - started
        assert await turn(url) == "reply-2"
        assert proxy.accepted == 2
        await clients.close()
    return took


async def test_a_reply_on_a_dead_connection_fails_within_its_limit_and_the_next_recovers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(reply_module, "CALL_SECONDS", 0.3)
    assert await _reply_after_a_silent_drop() < 2.0


@pytest.mark.trials
async def test_a_reply_on_a_dead_connection_fails_within_ten_seconds() -> None:
    assert await _reply_after_a_silent_drop() < LIMIT_SECONDS


def test_the_reply_clients_sockets_have_keepalive_set() -> None:
    connection = _socket_with_keepalive((socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP))
    try:
        assert connection.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE) != 0
        assert connection.getblocking() is False
        # The three times, read back from the socket on the platform the test runs on. macOS has
        # the idle time under another name (research.md, fact 8).
        idle = "TCP_KEEPALIVE" if sys.platform == "darwin" else "TCP_KEEPIDLE"
        for name, value in ((idle, 20), ("TCP_KEEPINTVL", 10), ("TCP_KEEPCNT", 2)):
            assert connection.getsockopt(socket.IPPROTO_TCP, getattr(socket, name)) == value, name
    finally:
        connection.close()


# --- the sign-in client: no connection kept between fetches


class _TokensOverHttp:
    """In place of MSAL: asks the stand-in for a token through Vy's own session."""

    def __init__(self, session: requests.Session, url: str) -> None:
        self._session = session
        self._url = url

    def remove_tokens_for_client(self) -> None:
        return None

    def acquire_token_for_client(self, scopes: list[str]) -> dict[str, Any]:
        del scopes
        answer = self._session.post(self._url, json={"type": "message"})
        return {"access_token": answer.json()["id"], "expires_in": 3600}


async def _sign_in_after_a_silent_drop() -> float:
    """Fetches, lets the network drop what is idle, and fetches again. Returns how long the
    second fetch took."""
    async with serve_replies() as service, serve_proxy(service.port) as proxy:
        url = f"http://127.0.0.1:{proxy.port}/v3/conversations/x/activities"
        loopback = HostSet("sign_in", frozenset({"127.0.0.1"}), frozenset({Token.CLIENT_SECRET}))
        guard = _guard()

        def session() -> SignInSession:
            made = SignInSession(guard, loopback)
            made.mount("http://", _Adapter())
            return made

        sign_in = SignIn(
            client_id="id",
            tenant_id="tenant",
            client_secret="made-up-secret",
            guard=guard,
            events=Events(),
            session_factory=session,
            app_factory=lambda made: _TokensOverHttp(made, url),
        )
        assert await sign_in.token(BOT_SCOPE) == "reply-1"
        proxy.silence_existing()
        started = time.monotonic()
        assert await sign_in.token(GRAPH_SCOPE) == "reply-2"
        took = time.monotonic() - started
        assert proxy.accepted == 2
    return took


async def test_a_fetch_after_a_silent_drop_uses_a_new_connection() -> None:
    assert await _sign_in_after_a_silent_drop() < 2.0


async def test_a_sign_in_call_that_is_never_answered_ends_at_its_read_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sign_in_module, "READ_SECONDS", 0.3)
    async with serve_replies() as service, serve_proxy(service.port) as proxy:
        loopback = HostSet("sign_in", frozenset({"127.0.0.1"}), frozenset({Token.CLIENT_SECRET}))
        session = SignInSession(_guard(), loopback)
        session.mount("http://", _Adapter())
        url = f"http://127.0.0.1:{proxy.port}/v3/conversations/x/activities"
        first = await asyncio.to_thread(session.post, url, json={})
        assert first.status_code == 200
        proxy.silence_existing()
        started = time.monotonic()
        with pytest.raises(requests.exceptions.RequestException):
            await asyncio.to_thread(session.post, url, json={})
        assert time.monotonic() - started < 2.0
        session.close()
