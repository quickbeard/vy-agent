"""The turn function and the way a handler replies (FR-003, FR-012, R3, R4;
contracts/commands.md), with facts 2 and 3 of research.md against a stand-in for the reply
service."""

from typing import Any

import pytest
from microsoft_agents.hosting.core import OutboundHostValidator

from tests.conftest import CapturedLog
from tests.standins.reply_service import ReplyService, serve_replies
from tests.teams.made_up import (
    GROUP_CHAT,
    MESSAGE_ID,
    PERSON,
    SOMEONE_ELSE,
    VY,
    group_message,
    mention_of,
    one_on_one_message,
    other_activity,
)
from vy_agent.commands.echo import register as register_echo
from vy_agent.core.commands import FAILED_LINE, Registry
from vy_agent.core.handling import Handling
from vy_agent.core.inbound import Admission, Arrival, Inbound, Outcome, Request
from vy_agent.core.ports import Replier, SwitchState
from vy_agent.guards.users import Everyone
from vy_agent.observability.counts import Counts
from vy_agent.observability.logging import Events
from vy_agent.outbound.hosts import CallGuard, RefusedCallError, reply_hosts
from vy_agent.outbound.reply import ReplyClients
from vy_agent.settings import Settings
from vy_agent.state.local_store import LocalStore
from vy_agent.teams.inbound import parse
from vy_agent.teams.turn import Teams, Turn

HTTP = Arrival(path="http")


class _Off:
    def state(self) -> SwitchState:
        return SwitchState.NONE

    def declining(self) -> bool:
        return False


class Pod:
    """Teams as a channel around the core, in the local mode, with a registry a test adds to."""

    def __init__(self) -> None:
        settings = Settings(_env_file=None)  # pyright: ignore[reportCallIssue]  # pydantic-settings' own argument
        self.counts = Counts(strict=True)
        self.registry = Registry()
        register_echo(self.registry)
        self.clients = ReplyClients(
            sign_in=None,
            guard=CallGuard(counts=self.counts, events=Events()),
            hosts=reply_hosts(settings),
            local_mode=True,
        )
        handling = Handling(
            store=LocalStore(ttl_seconds=600),
            users=Everyone(),
            commands=self.registry,
            counts=self.counts,
            events=Events(),
            switch=_Off(),
        )
        self.teams = Teams(handling=handling, clients=self.clients, app_id="")

    def turn(self, body: dict[str, Any]) -> Turn:
        return self.teams.turn(parse(body), arrival=HTTP)

    async def handle(self, body: dict[str, Any]) -> Outcome:
        turn = self.turn(body)
        assert turn.handle is not None
        return await turn.handle()


def _to(service: ReplyService, body: dict[str, Any]) -> dict[str, Any]:
    """The activity with the stand-in as its reply address."""
    return {**body, "serviceUrl": service.url}


# --- the turn function


async def test_the_turn_function_admits_and_hands_back_what_to_start() -> None:
    pod = Pod()
    turn = pod.turn(group_message("echo hello"))
    assert (turn.admission, turn.invoke, turn.activity_id) == (
        Admission.ADMITTED,
        False,
        MESSAGE_ID,
    )
    assert turn.handle is not None
    # Steps 2 to 4 have run, and nothing after them: the path has not acknowledged yet.
    assert pod.counts.snapshot() == {"activities{admission=admitted,type=message}": 1}
    await pod.clients.close()


async def test_an_invoke_is_marked_for_its_path_to_answer() -> None:
    pod = Pod()
    turn = pod.turn(other_activity("invoke"))
    assert turn.invoke
    assert turn.handle is not None
    assert await turn.handle() is Outcome.NOT_A_MESSAGE
    await pod.clients.close()


async def test_an_activity_that_is_not_admitted_has_nothing_to_start() -> None:
    class OtherTenants:
        def admit(self, inbound: Inbound) -> Admission:
            return Admission.OTHER_TENANT

        async def handle(self, inbound: Inbound, replier: Replier) -> Outcome:
            raise AssertionError("an activity that was not admitted is never handled")

    pod = Pod()
    teams = Teams(handling=OtherTenants(), clients=pod.clients, app_id="")
    turn = teams.turn(parse(group_message()), arrival=HTTP)
    assert (turn.admission, turn.handle) == (Admission.OTHER_TENANT, None)
    await pod.clients.close()


@pytest.mark.parametrize("missing", ["serviceUrl", "recipient"])
async def test_an_activity_with_no_reply_address_or_recipient_is_admitted_and_handled(
    missing: str,
) -> None:
    # Whether a reply can be sent is a reply's matter. An activity that lacks what one needs
    # is still acknowledged and handled, and almost none is ever replied to.
    pod = Pod()
    body = group_message("lunch at noon?", mention=False)
    del body[missing]
    turn = pod.turn(body)
    assert turn.admission is Admission.ADMITTED
    assert turn.handle is not None
    assert await turn.handle() is Outcome.UNADDRESSED
    await pod.clients.close()


async def test_a_request_with_no_reply_address_fails_as_a_send_does(log: CapturedLog) -> None:
    pod = Pod()
    body = group_message("echo hello")
    del body["serviceUrl"]
    assert await pod.handle(body) is Outcome.FAILED
    (line,) = log.events("request")
    assert (line["outcome"], line["command"]) == ("failed", "echo")
    await pod.clients.close()


async def test_a_command_after_someone_elses_mention_that_reads_as_vys_does_not_run() -> None:
    pod = Pod()
    body = group_message("echo hi")
    body["text"] = "<at>Vy</at> echo hi <at>Vy</at>"
    body["entities"] = [mention_of(SOMEONE_ELSE, "Vy"), mention_of()]
    async with serve_replies() as service:
        assert await pod.handle(_to(service, body)) is Outcome.NO_COMMAND
        assert [reply["text"] for reply in service.activities] == [
            "I don't know that command. I can do: echo."
        ]
        await pod.clients.close()


# --- a reply: plain text, to the conversation the request came from


async def test_a_reply_is_plain_text_with_no_entities_and_no_attachments() -> None:
    markdown = "**bold** [a link](https://example.test/x) ![a picture](https://example.test/y.png)"
    pod = Pod()
    async with serve_replies() as service:
        assert await pod.handle(_to(service, group_message(f"echo {markdown}"))) is Outcome.HANDLED
        (reply,) = service.activities
        await pod.clients.close()
    # On the wire: the text as it was typed, and the format that keeps Teams from rendering it.
    assert reply["type"] == "message"
    assert reply["text"] == markdown
    assert reply["textFormat"] == "plain"
    assert "entities" not in reply
    assert "attachments" not in reply
    assert "suggestedActions" not in reply
    assert "channelData" not in reply


async def test_a_reply_carries_no_entity_whatever_the_request_carried() -> None:
    # For a channel ID with a part after the colon, and for a product entity on the request,
    # the SDK puts an entity on what goes out, with the request's own value in it.
    pod = Pod()
    body = group_message("echo hello")
    body["channelId"] = "msteams:made-up-marker"
    body["entities"].append({"type": "ProductInfo", "id": "made-up-marker"})
    async with serve_replies() as service:
        assert await pod.handle(_to(service, body)) is Outcome.HANDLED
        (reply,) = service.activities
        await pod.clients.close()
    assert "entities" not in reply
    assert "made-up-marker" not in str(reply)
    assert (reply["text"], reply["textFormat"], reply["channelId"]) == ("hello", "plain", "msteams")


async def test_a_reply_goes_to_the_conversation_and_names_the_message_it_answers() -> None:
    pod = Pod()
    async with serve_replies() as service:
        await pod.handle(_to(service, group_message("echo hello")))
        (reply,) = service.activities
        (path,) = service.paths
        await pod.clients.close()
    assert path == f"/v3/conversations/{GROUP_CHAT}/activities/{MESSAGE_ID}"
    assert reply["replyToId"] == MESSAGE_ID
    assert reply["conversation"]["id"] == GROUP_CHAT
    assert reply["from"]["id"] == VY
    assert reply["recipient"]["id"] == PERSON


async def test_a_reply_in_the_one_on_one_chat() -> None:
    pod = Pod()
    async with serve_replies() as service:
        assert await pod.handle(_to(service, one_on_one_message("echo hello"))) is Outcome.HANDLED
        assert [reply["text"] for reply in service.activities] == ["hello"]
        await pod.clients.close()


# --- fact 2: a proactive send through the adapter, after the turn has ended


async def test_a_handler_replies_after_its_activity_was_acknowledged_and_more_than_once() -> None:
    sent: list[str] = []

    async def twice(request: Request, replier: Replier) -> None:
        await replier.send("first")
        sent.append("first")
        await replier.send("second")
        sent.append("second")

    pod = Pod()
    pod.registry.register("twice", twice)
    async with serve_replies() as service:
        turn = pod.turn(_to(service, group_message("twice")))
        # The turn function has returned, and the path acknowledges here. Nothing was sent, and
        # nothing of the SDK is open: the reply is a send of its own, made later.
        assert service.activities == []
        assert turn.handle is not None
        assert await turn.handle() is Outcome.HANDLED
        assert [reply["text"] for reply in service.activities] == ["first", "second"]
        assert sent == ["first", "second"]
        # Both sends used the one connection the reply clients keep (FR-021).
        assert service.distinct_connections == 1
        await pod.clients.close()


async def test_two_requests_each_reply_to_their_own_conversation() -> None:
    pod = Pod()
    async with serve_replies() as service:
        first = pod.turn(_to(service, group_message("echo one")))
        second = pod.turn(_to(service, one_on_one_message("echo two")))
        assert first.handle is not None
        assert second.handle is not None
        # Started in the other order: each holds its own reference.
        await second.handle()
        await first.handle()
        assert [(reply["text"], reply["conversation"]["id"]) for reply in service.activities] == [
            ("two", second_chat := one_on_one_message()["conversation"]["id"]),
            ("one", GROUP_CHAT),
        ]
        assert second_chat != GROUP_CHAT
        await pod.clients.close()


# --- fact 3: the SDK's outbound host validator, and what Vy relies on


async def test_the_sdks_host_validator_refuses_a_loopback_reply_address() -> None:
    # Fact 3 does not hold: switched on, the SDK's validator takes `https` alone and refuses a
    # loopback address, so it would refuse every reply address of the local mode. Vy does not
    # use it. Its own check stands in front of every reply, in every mode (R6).
    async with serve_replies() as service:
        sdk = OutboundHostValidator(
            ["localhost", "127.0.0.1"], enabled=True, include_default_microsoft_hosts=False
        )
        assert not sdk.is_allowed(service.url)
        assert not sdk.is_allowed(f"https://127.0.0.1:{service.port}/")
        pod = Pod()
        assert await pod.handle(_to(service, group_message("echo hello"))) is Outcome.HANDLED
        assert [reply["text"] for reply in service.activities] == ["hello"]
        await pod.clients.close()


async def test_in_the_local_mode_a_reply_address_that_is_not_loopback_gets_no_reply(
    log: CapturedLog,
) -> None:
    pod = Pod()
    body = group_message("echo hello", reply_address="https://reply.example.test/teams/")
    assert await pod.handle(body) is Outcome.FAILED
    assert pod.counts.value("refused_calls") >= 1
    (line,) = log.events("request")
    assert (line["outcome"], line["error"]) == ("failed", RefusedCallError.__name__)
    await pod.clients.close()


# --- a send that fails posts nothing


async def test_a_send_that_fails_is_the_handlers_failure_and_posts_nothing(
    log: CapturedLog,
) -> None:
    pod = Pod()
    async with serve_replies() as service:
        service.fail_with = 500
        outcome = await pod.handle(_to(service, group_message("echo made-up-marker")))
        assert outcome is Outcome.FAILED
        # Neither the echo nor an exception's text reached the chat. The SDK's default error
        # handler would have posted "Exception caught : ..." here.
        assert service.activities == []
        service.fail_with = None
        assert await pod.handle(
            _to(service, group_message("fail", message_id="1798150299999"))
        ) is (Outcome.NO_COMMAND)
        await pod.clients.close()
    assert "made-up-marker" not in log.text
    assert "Exception caught" not in log.text


async def test_a_handler_that_fails_gets_the_fixed_error_on_the_wire() -> None:
    async def fail(request: Request, replier: Replier) -> None:
        raise RuntimeError(f"a handler's own words about {request.text}")

    pod = Pod()
    pod.registry.register("fail", fail)
    async with serve_replies() as service:
        outcome = await pod.handle(_to(service, group_message("fail made-up-marker")))
        assert outcome is Outcome.FAILED
        (reply,) = service.activities
        await pod.clients.close()
    assert reply["text"] == FAILED_LINE
    assert reply["textFormat"] == "plain"


async def test_the_adapters_error_handler_is_vys_and_raises_what_it_is_given() -> None:
    pod = Pod()
    adapter = pod.teams._adapter  # pyright: ignore[reportPrivateUsage]  # the handler under test
    assert adapter.on_turn_error is not None
    with pytest.raises(LookupError):
        await adapter.on_turn_error(None, LookupError("x"))  # pyright: ignore[reportArgumentType]  # no turn is needed
    await pod.clients.close()
