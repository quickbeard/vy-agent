"""The client factory Vy gives the Agents SDK's adapter (FR-021, R6; fact 4 of research.md)."""

from typing import cast

import pytest
from microsoft_agents.activity import Activity
from microsoft_agents.hosting.core.authorization import ClaimsIdentity
from microsoft_agents.hosting.core.turn_context import TurnContext

from tests.conftest import CapturedLog
from tests.standins.reply_service import serve_replies
from vy_agent.observability.counts import Counts
from vy_agent.observability.logging import Events
from vy_agent.outbound.hosts import CallGuard, HostSet, RefusedCallError, Token, reply_hosts
from vy_agent.outbound.reply import ReplyClients
from vy_agent.outbound.sign_in import SignIn
from vy_agent.settings import Settings

CHAT = "19:0123456789abcdef0123456789abcdef@thread.v2"
# The SDK's adapter passes its claims and its turn; the factory reads neither.
NO_CLAIMS = cast(ClaimsIdentity, None)
NO_CONTEXT = cast(TurnContext, None)


def _local() -> tuple[ReplyClients, Counts]:
    counts = Counts(strict=True)
    guard = CallGuard(counts=counts, events=Events())
    hosts = reply_hosts(Settings(_env_file=None))  # pyright: ignore[reportCallIssue]  # pydantic-settings' own argument
    return ReplyClients(sign_in=None, guard=guard, hosts=hosts, local_mode=True), counts


def _message(text: str) -> Activity:
    return Activity(type="message", text=text)


async def _turn(clients: ReplyClients, url: str, text: str) -> str | None:
    """One turn as the SDK's adapter makes it: a client, a send, and the client closed."""
    client = await clients.create_connector_client(None, NO_CLAIMS, url, "audience")
    try:
        response = await client.conversations.send_to_conversation(CHAT, _message(text))
        return response.id
    finally:
        await client.close()


async def test_two_turns_use_one_connection_to_the_reply_host() -> None:
    clients, _ = _local()
    async with serve_replies() as service:
        assert await _turn(clients, service.url, "first") == "reply-1"
        assert await _turn(clients, service.url, "second") == "reply-2"
        assert await _turn(clients, service.url, "third") == "reply-3"
        assert [activity["text"] for activity in service.activities] == ["first", "second", "third"]
        assert service.distinct_connections == 1
        await clients.close()


async def test_closing_a_turns_client_leaves_the_shared_connector_open() -> None:
    clients, _ = _local()
    async with serve_replies() as service:
        client = await clients.create_connector_client(None, NO_CLAIMS, service.url, "audience")
        connector = client.client.connector
        await client.close()
        assert client.client.closed
        assert connector is not None
        assert not connector.closed
        await clients.close()
        assert connector.closed


async def test_in_the_local_mode_no_token_is_sent() -> None:
    clients, _ = _local()
    async with serve_replies() as service:
        await _turn(clients, service.url, "hello")
        assert service.authorizations == [None]
        await clients.close()


async def test_a_reply_address_off_the_list_gets_no_client_and_no_call(log: CapturedLog) -> None:
    clients, counts = _local()
    with pytest.raises(RefusedCallError):
        await clients.create_connector_client(
            None, NO_CLAIMS, "https://reply.example.test/teams/", "a"
        )
    assert counts.value("refused_calls") == 1
    assert log.events("refused_call")[0]["host"] == "reply.example.test"
    await clients.close()


async def test_a_redirect_is_never_followed() -> None:
    clients, counts = _local()
    async with serve_replies() as service, serve_replies() as elsewhere:
        service.redirect_to = f"{elsewhere.url}v3/conversations/x/activities"
        with pytest.raises(RefusedCallError):
            await _turn(clients, service.url, "hello")
        assert elsewhere.activities == []
        assert counts.value("refused_calls") == 1
        await clients.close()


async def test_the_bot_token_goes_to_a_listed_reply_host_only() -> None:
    class OneToken:
        asked: list[str] = []  # noqa: RUF012 - a stand-in's record

        async def token(self, scope: str) -> str:
            self.asked.append(scope)
            return "made-up-bot-token"

    counts = Counts(strict=True)
    guard = CallGuard(counts=counts, events=Events())
    hosts = HostSet("reply", frozenset({"smba.trafficmanager.net"}), frozenset({Token.BOT}))
    sign_in = OneToken()
    clients = ReplyClients(
        sign_in=cast(SignIn, sign_in), guard=guard, hosts=hosts, local_mode=False
    )  # pyright: ignore[reportArgumentType]  # a stand-in for the sign-in
    with pytest.raises(RefusedCallError):
        await clients.create_connector_client(None, NO_CLAIMS, "https://reply.example.test/", "a")
    assert sign_in.asked == []
    client = await clients.create_connector_client(
        None, NO_CLAIMS, "https://smba.trafficmanager.net/teams", "a"
    )
    assert client.client.headers["Authorization"] == "Bearer made-up-bot-token"
    assert sign_in.asked == ["https://api.botframework.com/.default"]
    await client.close()
    await clients.close()


async def test_the_user_token_client_holds_nothing() -> None:
    clients, _ = _local()
    user_tokens = await clients.create_user_token_client(NO_CONTEXT, NO_CLAIMS)
    await user_tokens.close()
    await clients.close()


async def test_a_request_with_an_address_of_its_own_is_refused_before_it_is_sent() -> None:
    clients, counts = _local()
    async with serve_replies() as service, serve_replies() as elsewhere:
        client = await clients.create_connector_client(None, NO_CLAIMS, service.url, "audience")
        outside = f"http://reply.example.test:{elsewhere.port}/v3/conversations/x/activities"
        with pytest.raises(RefusedCallError):
            await client.client.post(outside, json={"type": "message"})
        assert counts.value("refused_calls") == 1
        assert elsewhere.activities == []
        # A request to the reply host itself still goes through the same session.
        sent = await client.conversations.send_to_conversation(CHAT, _message("still fine"))
        assert sent.id == "reply-1"
        await client.close()
        await clients.close()


async def test_every_request_of_a_listed_host_carries_the_bot_token_and_no_other_host_does() -> (
    None
):
    class OneToken:
        async def token(self, scope: str) -> str:
            del scope
            return "made-up-bot-token"

    counts = Counts(strict=True)
    guard = CallGuard(counts=counts, events=Events())
    hosts = HostSet("reply", frozenset({"smba.trafficmanager.net"}), frozenset({Token.BOT}))
    clients = ReplyClients(
        sign_in=cast(SignIn, OneToken()), guard=guard, hosts=hosts, local_mode=False
    )
    client = await clients.create_connector_client(
        None, NO_CLAIMS, "https://smba.trafficmanager.net/teams", "a"
    )
    with pytest.raises(RefusedCallError):
        await client.client.post("https://reply.example.test/v3/conversations/x/activities")
    assert counts.value("refused_calls") == 1
    await client.close()
    await clients.close()
