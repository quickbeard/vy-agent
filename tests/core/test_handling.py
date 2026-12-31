"""The order of checks, from step 4 on (FR-005, FR-009 to FR-012, FR-028, FR-066, FR-073;
data-model.md `Outcome`).

Steps 2 and 3, the tenant and the listed conversations, are phase 4's, with the outcomes
`too_long` and `busy`; the rule that takes a `messageUpdate` for its message is phase 6's.
"""

import asyncio
from datetime import timedelta

import pytest

from tests.conftest import CapturedLog
from tests.core.made_up import (
    ANALYST,
    ANOTHER_CHAT,
    GROUP_CHAT,
    MENTION,
    PERSON,
    SENT_AT,
    SOMEONE_ELSE,
    VY,
    group_message,
    one_on_one_message,
    unaddressed_message,
)
from vy_agent.core.commands import DECLINED_LINE, FAILED_LINE, Registry
from vy_agent.core.handling import Handling
from vy_agent.core.inbound import Admission, ConversationKind, Inbound, Kind, Outcome, Request
from vy_agent.core.ports import ClaimResult, Replier, SwitchState
from vy_agent.observability.counts import Counts
from vy_agent.observability.logging import Arrivals, Events
from vy_agent.state.local_store import LocalStore

HOUR = 3600.0


class Clock:
    """A clock a test moves by hand."""

    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class Replies:
    """A stand-in for the way to reply: it keeps what it was sent."""

    def __init__(self, *, fails: bool = False) -> None:
        self.sent: list[str] = []
        self.fails = fails

    async def send(self, text: str) -> None:
        if self.fails:
            raise ConnectionError(f"could not send {text}")
        self.sent.append(text)


class Listed:
    """A stand-in for `Users`: the directory object IDs it answers, and what it was asked."""

    def __init__(self, *allowed: str | None) -> None:
        self.allowed = set(allowed)
        self.asked: list[str | None] = []

    def allows(self, sender_object_id: str | None) -> bool:
        self.asked.append(sender_object_id)
        return sender_object_id in self.allowed


class Switch:
    """A stand-in for the decline-everything switch."""

    def __init__(self, *, on: bool = False) -> None:
        self.on = on

    def state(self) -> SwitchState:
        return SwitchState.ON if self.on else SwitchState.OFF

    def declining(self) -> bool:
        return self.on


class Commands:
    """Two commands, and what each handler was given."""

    def __init__(self, clock: Clock) -> None:
        self.requests: list[Request] = []
        self.registry = Registry()
        self.registry.register("echo", self.echo)
        self.registry.register("fail", self.fail)
        self.registry.register("slow", self.slow)
        self._clock = clock

    async def echo(self, request: Request, replier: Replier) -> None:
        self.requests.append(request)
        self._clock.now += 0.25  # the time the reply takes
        await replier.send(request.text)

    async def fail(self, request: Request, replier: Replier) -> None:
        self.requests.append(request)
        raise RuntimeError(f"a handler's own words about {request.text}")

    async def slow(self, request: Request, replier: Replier) -> None:
        self.requests.append(request)
        await asyncio.sleep(30)
        await replier.send("too late")


class Pod:
    """The core of one pod, with stand-ins around it."""

    def __init__(
        self,
        *,
        users: Listed | None = None,
        switch: Switch | None = None,
        store: object | None = None,
        arrival_log: bool = False,
        handler_seconds: float = 60.0,
        not_a_user_lines: int = 1024,
    ) -> None:
        self.clock = Clock()
        self.counts = Counts(strict=True)
        self.store = store if store is not None else LocalStore(ttl_seconds=600)
        self.users = users if users is not None else Listed(ANALYST)
        self.switch = switch if switch is not None else Switch()
        self.commands = Commands(self.clock)
        self.replies = Replies()
        self.handling = Handling(
            store=self.store,  # pyright: ignore[reportArgumentType]  # a stand-in, in some tests
            users=self.users,
            commands=self.commands.registry,
            counts=self.counts,
            events=Events(),
            switch=self.switch,
            arrivals=Arrivals() if arrival_log else None,
            handler_seconds=handler_seconds,
            clock=self.clock,
            not_a_user_lines=not_a_user_lines,
        )

    async def handle(self, inbound: Inbound) -> Outcome:
        return await self.handling.handle(inbound, self.replies)

    def claims(self) -> int:
        assert isinstance(self.store, LocalStore)
        return len(self.store)


# --- step 4, in `admit`: the count of every activity, and the arrival log


def test_admit_counts_an_activity_by_its_type_and_writes_no_line_as_production(
    log: CapturedLog,
) -> None:
    pod = Pod()
    assert pod.handling.admit(group_message()) is Admission.ADMITTED
    assert pod.handling.admit(group_message(kind=Kind.OTHER, type="conversationUpdate")) is (
        Admission.ADMITTED
    )
    assert pod.counts.value("activities", type="message", admission="admitted") == 1
    assert pod.counts.value("activities", type="conversationUpdate", admission="admitted") == 1
    assert log.lines == []


def test_outside_production_an_arrival_is_logged_by_its_ids_and_type(log: CapturedLog) -> None:
    pod = Pod(arrival_log=True)
    pod.handling.admit(unaddressed_message("made-up-marker words nobody may log"))
    (line,) = log.lines
    assert line["event"] == "arrived"
    assert (line["activity"], line["type"], line["conversation"]) == (
        "1798150291475",
        "message",
        GROUP_CHAT,
    )
    # Nothing of the text or the sender (FR-065).
    assert "requester" not in line
    assert "made-up-marker" not in log.text
    assert PERSON not in log.text
    assert ANALYST not in log.text


# --- step 5: a message, or not


@pytest.mark.parametrize("kind", ["conversationUpdate", "installationUpdate", "invoke"])
async def test_an_activity_that_is_not_a_message_is_counted_and_left_alone(
    kind: str, log: CapturedLog
) -> None:
    pod = Pod()
    outcome = await pod.handle(group_message(kind=Kind.OTHER, type=kind))
    assert outcome is Outcome.NOT_A_MESSAGE
    assert pod.counts.value("dropped", reason="not_a_message", type=kind) == 1
    assert pod.replies.sent == []
    assert pod.users.asked == []
    assert pod.claims() == 0
    assert log.lines == []


async def test_an_update_is_an_edit_and_is_ignored(log: CapturedLog) -> None:
    # Every update, until the rule of FR-054 is built in phase 6.
    pod = Pod()
    update = group_message(kind=Kind.MESSAGE_UPDATE, type="messageUpdate")
    assert await pod.handle(update) is Outcome.EDIT
    assert pod.counts.value("dropped", reason="edit", type="messageUpdate") == 1
    assert pod.replies.sent == []
    assert pod.claims() == 0
    assert log.lines == []


# --- step 6: addressed to Vy, or not


async def test_a_message_that_is_not_addressed_goes_no_further_and_leaves_one_count(
    log: CapturedLog,
) -> None:
    pod = Pod()
    outcome = await pod.handle(unaddressed_message("echo made-up-marker"))
    assert outcome is Outcome.UNADDRESSED
    # Not parsed, not deduplicated, not written to shared state, no line: a count (FR-005).
    assert pod.counts.snapshot() == {"dropped{reason=unaddressed,type=message}": 1}
    assert pod.replies.sent == []
    assert pod.commands.requests == []
    assert pod.users.asked == []
    assert pod.claims() == 0
    assert log.lines == []


async def test_text_that_reads_like_a_mention_is_not_addressed() -> None:
    pod = Pod()
    assert await pod.handle(unaddressed_message("@Vy echo hello")) is Outcome.UNADDRESSED
    assert await pod.handle(unaddressed_message(f"{MENTION} echo hello")) is Outcome.UNADDRESSED
    assert pod.replies.sent == []


async def test_outside_production_an_unaddressed_message_has_its_arrival_line_alone(
    log: CapturedLog,
) -> None:
    pod = Pod(arrival_log=True)
    message = unaddressed_message()
    pod.handling.admit(message)
    await pod.handle(message)
    assert [line["event"] for line in log.lines] == ["arrived"]


# --- step 6a: one of the agent's users, or not (FR-073)


async def test_a_sender_who_is_not_a_user_gets_no_reply_and_no_claim_and_is_counted(
    log: CapturedLog,
) -> None:
    pod = Pod(users=Listed())
    outcome = await pod.handle(group_message())
    assert outcome is Outcome.NOT_A_USER
    assert pod.users.asked == [ANALYST]
    assert pod.replies.sent == []
    assert pod.commands.requests == []
    assert pod.claims() == 0
    assert pod.counts.snapshot() == {"dropped{reason=not_a_user,type=message}": 1}
    (line,) = log.lines
    assert line["event"] == "not_a_user"
    assert (line["activity"], line["conversation"], line["requester"]) == (
        "1798150291475",
        GROUP_CHAT,
        PERSON,
    )
    # The person's directory object ID is in no line (FR-073).
    assert ANALYST not in log.text


async def test_the_check_of_users_comes_after_the_addressed_check() -> None:
    # Teams delivers every member's every message: one that does not mention the agent is
    # dropped as anyone's is, and the count of refused senders does not include it.
    pod = Pod(users=Listed())
    assert await pod.handle(unaddressed_message()) is Outcome.UNADDRESSED
    assert pod.users.asked == []
    assert pod.counts.total("dropped") == 1
    assert pod.counts.value("dropped", reason="not_a_user", type="message") == 0


async def test_a_sender_with_no_directory_object_id_is_asked_about_as_none() -> None:
    pod = Pod(users=Listed())
    assert await pod.handle(group_message(sender_object_id=None)) is Outcome.NOT_A_USER
    assert pod.users.asked == [None]


async def test_a_refused_sender_is_logged_at_most_once_an_hour_and_counted_every_time(
    log: CapturedLog,
) -> None:
    pod = Pod(users=Listed())
    for number in range(5):
        await pod.handle(group_message(id=f"179815029{number}"))
        pod.clock.now += 60
    # It counts arrivals, so a second copy of one message is counted again: nothing was claimed.
    await pod.handle(group_message(id="1798150290"))
    assert pod.counts.value("dropped", reason="not_a_user", type="message") == 6
    assert len(log.events("not_a_user")) == 1
    pod.clock.now += HOUR
    await pod.handle(group_message(id="1798150299"))
    assert [line["activity"] for line in log.events("not_a_user")] == ["1798150290", "1798150299"]


async def test_each_refused_requester_has_a_line_of_their_own(log: CapturedLog) -> None:
    pod = Pod(users=Listed())
    await pod.handle(group_message())
    await pod.handle(group_message(sender_id=SOMEONE_ELSE, conversation_id=ANOTHER_CHAT))
    assert [(line["requester"], line["conversation"]) for line in log.events("not_a_user")] == [
        (PERSON, GROUP_CHAT),
        (SOMEONE_ELSE, ANOTHER_CHAT),
    ]


async def test_the_table_of_refused_requesters_drops_its_oldest_and_leaves_no_one_out(
    log: CapturedLog,
) -> None:
    pod = Pod(users=Listed(), not_a_user_lines=2)
    first, second, third = "29:made-up-1", "29:made-up-2", "29:made-up-3"
    for requester in (first, second, third, first):
        await pod.handle(group_message(sender_id=requester))
        pod.clock.now += 1
    # The third pushed the first out, so the first is logged again sooner than an hour.
    assert [line["requester"] for line in log.events("not_a_user")] == [
        first,
        second,
        third,
        first,
    ]
    # The second was pushed out in turn, by the first's return; the third is still held.
    await pod.handle(group_message(sender_id=third))
    assert len(log.events("not_a_user")) == 4


async def test_a_refused_message_with_no_id_has_the_line_without_an_activity(
    log: CapturedLog,
) -> None:
    pod = Pod(users=Listed())
    assert await pod.handle(group_message(id=None)) is Outcome.NOT_A_USER
    (line,) = log.events("not_a_user")
    assert "activity" not in line
    assert (line["conversation"], line["requester"]) == (GROUP_CHAT, PERSON)


async def test_a_refused_sender_gets_no_notice_while_the_switch_is_on(log: CapturedLog) -> None:
    pod = Pod(users=Listed(), switch=Switch(on=True))
    assert await pod.handle(group_message()) is Outcome.NOT_A_USER
    assert pod.replies.sent == []


async def test_a_user_of_the_agent_passes_the_check_and_is_answered() -> None:
    pod = Pod(users=Listed(ANALYST))
    assert await pod.handle(group_message()) is Outcome.HANDLED
    assert pod.replies.sent == ["hello"]
    assert pod.counts.value("dropped", reason="not_a_user", type="message") == 0


# --- step 7: claimed, by its ID in its conversation


async def test_an_activity_with_no_id_is_dropped_and_counted(log: CapturedLog) -> None:
    pod = Pod()
    assert await pod.handle(group_message(id=None)) is Outcome.NO_ID
    assert pod.counts.value("dropped", reason="no_id", type="message") == 1
    assert pod.replies.sent == []
    assert pod.claims() == 0
    (line,) = log.events("request")
    assert line["outcome"] == "no_id"
    assert "activity" not in line
    assert (line["conversation"], line["requester"]) == (GROUP_CHAT, PERSON)


async def test_an_activity_that_arrives_twice_is_answered_once(log: CapturedLog) -> None:
    pod = Pod()
    assert await pod.handle(group_message()) is Outcome.HANDLED
    assert await pod.handle(group_message()) is Outcome.DUPLICATE
    assert pod.replies.sent == ["hello"]
    assert pod.counts.value("duplicates") == 1
    assert [line["outcome"] for line in log.events("request")] == ["handled", "duplicate"]


async def test_one_id_from_two_conversations_is_two_activities() -> None:
    pod = Pod()
    assert await pod.handle(group_message()) is Outcome.HANDLED
    assert await pod.handle(group_message(conversation_id=ANOTHER_CHAT)) is Outcome.HANDLED
    assert pod.replies.sent == ["hello", "hello"]
    assert pod.counts.value("duplicates") == 0


async def test_the_claim_is_made_after_the_addressed_check() -> None:
    pod = Pod()
    await pod.handle(unaddressed_message())
    assert pod.claims() == 0
    await pod.handle(group_message())
    assert pod.claims() == 1


class _NoStore:
    """A store that is unavailable, or that fails outright."""

    def __init__(self, *, raises: bool) -> None:
        self.raises = raises

    async def claim(self, conversation_id: str, activity_id: str) -> ClaimResult:
        if self.raises:
            raise OSError("the store's own words")
        return ClaimResult.UNAVAILABLE


@pytest.mark.parametrize("raises", [False, True])
async def test_a_store_that_gives_no_answer_does_not_stop_a_request(raises: bool) -> None:
    # The store's fallback is the store's own (FR-010). Whatever reaches the core as no answer
    # is handled and not dropped: an answer twice is the better failure of the two.
    pod = Pod(store=_NoStore(raises=raises))
    assert await pod.handle(group_message()) is Outcome.HANDLED
    assert pod.replies.sent == ["hello"]


# --- step 8: the decline-everything switch


async def test_while_the_switch_is_on_a_request_gets_the_notice_and_no_command_runs(
    log: CapturedLog,
) -> None:
    pod = Pod(switch=Switch(on=True))
    assert await pod.handle(group_message("<at>Vy</at> echo made-up-marker")) is Outcome.DECLINED
    assert pod.replies.sent == [DECLINED_LINE]
    assert pod.commands.requests == []
    assert pod.counts.value("requests", outcome="declined") == 1
    (line,) = log.events("request")
    assert line["outcome"] == "declined"
    assert "command" not in line
    assert "made-up-marker" not in log.text


async def test_while_the_switch_is_on_an_unaddressed_message_is_dropped_as_always() -> None:
    pod = Pod(switch=Switch(on=True))
    assert await pod.handle(unaddressed_message()) is Outcome.UNADDRESSED
    assert pod.replies.sent == []


async def test_while_the_switch_is_on_a_message_that_arrives_twice_gets_one_notice() -> None:
    pod = Pod(switch=Switch(on=True))
    assert await pod.handle(group_message()) is Outcome.DECLINED
    assert await pod.handle(group_message()) is Outcome.DUPLICATE
    assert pod.replies.sent == [DECLINED_LINE]


async def test_turned_off_again_the_switch_lets_requests_through() -> None:
    switch = Switch(on=True)
    pod = Pod(switch=switch)
    await pod.handle(group_message())
    switch.on = False
    assert await pod.handle(group_message(id="1798150299999")) is Outcome.HANDLED


# --- step 9: routed to a command


async def test_a_handler_is_given_who_asked_where_and_the_text_after_the_command_word() -> None:
    pod = Pod()
    quoted = '<quoted messageId="1798150200000"></quoted>'
    message = group_message(
        f"{quoted}{MENTION} Echo  Hello, <b>World</b>", quoted_ids=("1798150200000",)
    )
    assert await pod.handle(message) is Outcome.HANDLED
    (request,) = pod.commands.requests
    assert request == Request(
        activity_id="1798150291475",
        requester_id=PERSON,
        conversation_id=GROUP_CHAT,
        conversation_kind=ConversationKind.GROUP_CHAT,
        text="Hello, <b>World</b>",
        requester_object_id=ANALYST,
    )
    assert pod.replies.sent == ["Hello, <b>World</b>"]


async def test_in_the_one_on_one_chat_no_mention_is_needed() -> None:
    pod = Pod()
    assert await pod.handle(one_on_one_message("echo hello")) is Outcome.HANDLED
    (request,) = pod.commands.requests
    assert request.conversation_kind is ConversationKind.ONE_ON_ONE
    assert pod.replies.sent == ["hello"]


@pytest.mark.parametrize(
    "text",
    [
        f"{MENTION} sing a song",  # a word that is no command
        MENTION,  # a mention and nothing else
        f"hello {MENTION} echo this",  # a mention that is not first
    ],
)
async def test_a_message_that_names_no_command_gets_the_line_that_lists_them(
    text: str, log: CapturedLog
) -> None:
    pod = Pod()
    assert await pod.handle(group_message(text)) is Outcome.NO_COMMAND
    assert pod.replies.sent == ["I don't know that command. I can do: echo, fail, slow."]
    assert pod.commands.requests == []
    assert pod.counts.value("requests", outcome="no_command") == 1
    (line,) = log.events("request")
    # Never a word that matched none: it is what a person typed.
    assert "command" not in line
    assert "sing" not in log.text


@pytest.mark.parametrize(
    "text",
    [
        f"echo {MENTION} hello",  # a command's word, and it comes before the mention
        f"echo hello {MENTION}",
    ],
)
async def test_a_commands_word_before_the_mention_selects_nothing(text: str) -> None:
    # The word after Vy's mention selects the command, so a mention that is not first
    # selects none, whatever the first word is (FR-007; the spec's edge cases).
    pod = Pod()
    assert await pod.handle(group_message(text)) is Outcome.NO_COMMAND
    assert pod.commands.requests == []
    assert pod.replies.sent == ["I don't know that command. I can do: echo, fail, slow."]


async def test_a_mention_that_is_not_known_to_be_vys_leads_to_no_command() -> None:
    # Another account's mention read exactly as Vy's and came first, so the adapter gave the
    # core no text for Vy's own. Vy is mentioned, and no word is known to follow its mention.
    pod = Pod()
    message = group_message(
        f"{MENTION} echo hi {MENTION}", mentioned_ids=(SOMEONE_ELSE, VY), own_mention_texts=()
    )
    assert await pod.handle(message) is Outcome.NO_COMMAND
    assert pod.commands.requests == []


async def test_a_quote_placeholder_before_the_mention_does_not_keep_it_from_leading() -> None:
    pod = Pod()
    quoted = '<quoted messageId="1798150200000"></quoted>'
    message = group_message(f"{quoted} {MENTION} echo hello", quoted_ids=("1798150200000",))
    assert await pod.handle(message) is Outcome.HANDLED
    assert pod.replies.sent == ["hello"]


async def test_in_the_one_on_one_chat_the_first_word_selects_wherever_a_mention_sits() -> None:
    pod = Pod()
    mentioned = {"mentioned_ids": (VY,), "own_mention_texts": (MENTION,)}
    assert await pod.handle(one_on_one_message(f"echo {MENTION} hello", **mentioned)) is (
        Outcome.HANDLED
    )
    assert await pod.handle(
        one_on_one_message(f"{MENTION} echo again", id="1798150299999", **mentioned)
    ) is (Outcome.HANDLED)
    assert pod.replies.sent == ["hello", "again"]


async def test_a_cancellation_a_handler_lets_out_is_that_handlers_failure(
    log: CapturedLog,
) -> None:
    # A handler that waits on work of its own which was cancelled. The request's own task is
    # not being cancelled, so this is a failure like any other, and `handle` does not raise.
    async def waits_on_cancelled_work(request: Request, replier: Replier) -> None:
        work = asyncio.ensure_future(asyncio.sleep(30))
        work.cancel()
        await work

    pod = Pod()
    pod.commands.registry.register("cancelled", waits_on_cancelled_work)
    assert await pod.handle(group_message(f"{MENTION} cancelled")) is Outcome.FAILED
    assert pod.replies.sent == [FAILED_LINE]
    assert pod.counts.value("handler_failures", error="CancelledError") == 1
    (line,) = log.events("request")
    assert (line["outcome"], line["command"], line["error"]) == (
        "failed",
        "cancelled",
        "CancelledError",
    )


async def test_a_cancellation_let_out_by_a_send_of_vys_own_does_not_make_handle_raise(
    log: CapturedLog,
) -> None:
    class Cancelling(Replies):
        async def send(self, text: str) -> None:
            raise asyncio.CancelledError

    pod = Pod()
    pod.replies = Cancelling()
    assert await pod.handle(group_message(f"{MENTION} sing")) is Outcome.FAILED
    (line,) = log.events("request")
    assert (line["outcome"], line["error"]) == ("failed", "CancelledError")


async def test_a_request_whose_own_task_is_cancelled_ends_as_cancelled() -> None:
    # A stopping pod ends what it could not finish. That is not a handler's failure, and it
    # is not hidden: the task ends as cancelled, and the pod logs the request by its ID.
    pod = Pod()
    task = asyncio.ensure_future(pod.handle(group_message(f"{MENTION} slow")))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert pod.replies.sent == []


async def test_the_request_line_has_its_ids_its_outcome_and_its_times(log: CapturedLog) -> None:
    pod = Pod()
    message = group_message(
        f"{MENTION} echo made-up-marker",
        received_tick=pod.clock.now,
        received_at=SENT_AT + timedelta(milliseconds=400),
    )
    pod.clock.now += 0.05  # until the path has acknowledged and started `handle`
    assert await pod.handle(message) is Outcome.HANDLED
    (line,) = log.lines
    assert line == {
        "at": line["at"],
        "level": "info",
        "event": "request",
        "pod": "test-pod",
        "activity": "1798150291475",
        "conversation": GROUP_CHAT,
        "requester": PERSON,
        "outcome": "handled",
        "command": "echo",
        "ack_ms": 50,
        "reply_ms": 300,
        "delay_ms": 400,
    }
    assert pod.counts.value("requests", outcome="handled", command="echo") == 1
    # No text, and no directory object ID (FR-028, FR-073).
    assert "made-up-marker" not in log.text
    assert ANALYST not in log.text


async def test_a_request_that_carries_no_times_has_a_line_without_them(log: CapturedLog) -> None:
    pod = Pod()
    await pod.handle(group_message(timestamp=None))
    (line,) = log.events("request")
    assert "ack_ms" not in line
    assert "reply_ms" not in line
    assert "delay_ms" not in line


async def test_a_handler_that_fails_gets_the_fixed_error_and_is_recorded_without_content(
    log: CapturedLog,
) -> None:
    pod = Pod()
    assert await pod.handle(group_message(f"{MENTION} fail made-up-marker")) is Outcome.FAILED
    assert pod.replies.sent == [FAILED_LINE]
    assert pod.counts.value("handler_failures", error="RuntimeError") == 1
    assert pod.counts.value("requests", outcome="failed", command="fail") == 1
    (line,) = log.events("request")
    assert (line["outcome"], line["command"], line["error"]) == ("failed", "fail", "RuntimeError")
    assert line["level"] == "error"
    # The exception's type, never its text.
    assert "made-up-marker" not in log.text
    assert "own words" not in log.text
    # Other requests are unaffected (FR-012).
    assert await pod.handle(group_message(id="1798150299999")) is Outcome.HANDLED


async def test_a_handler_that_outlives_its_limit_is_stopped_and_gets_the_fixed_error(
    log: CapturedLog,
) -> None:
    pod = Pod(handler_seconds=0.05)
    assert await pod.handle(group_message(f"{MENTION} slow")) is Outcome.FAILED
    assert pod.replies.sent == [FAILED_LINE]
    assert pod.counts.value("handler_failures", error="TimeoutError") == 1
    (line,) = log.events("request")
    assert (line["outcome"], line["error"]) == ("failed", "TimeoutError")


async def test_handle_never_raises_when_even_the_fixed_error_can_not_be_sent(
    log: CapturedLog,
) -> None:
    pod = Pod()
    pod.replies.fails = True
    assert await pod.handle(group_message()) is Outcome.FAILED
    assert pod.counts.value("handler_failures", error="ConnectionError") == 1
    (line,) = log.events("request")
    assert (line["outcome"], line["error"]) == ("failed", "ConnectionError")
    assert "could not send" not in log.text


async def test_a_fixed_line_that_can_not_be_sent_is_recorded_by_the_errors_type(
    log: CapturedLog,
) -> None:
    pod = Pod()
    pod.replies.fails = True
    assert await pod.handle(group_message(f"{MENTION} sing")) is Outcome.NO_COMMAND
    (line,) = log.events("request")
    assert (line["outcome"], line["error"]) == ("no_command", "ConnectionError")
    assert "reply_ms" not in line


async def test_handle_never_raises_when_a_part_of_vy_fails(log: CapturedLog) -> None:
    class Broken(Listed):
        def allows(self, sender_object_id: str | None) -> bool:
            raise LookupError(f"could not look up {sender_object_id}")

    pod = Pod(users=Broken())
    assert await pod.handle(group_message()) is Outcome.FAILED
    # Nothing was sent: a sender nobody checked gets no line of any kind.
    assert pod.replies.sent == []
    assert pod.claims() == 0
    (line,) = log.events("request")
    assert (line["outcome"], line["error"]) == ("failed", "LookupError")
    assert ANALYST not in log.text
