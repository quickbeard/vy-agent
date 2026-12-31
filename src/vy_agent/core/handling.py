"""The order of checks: `admit` and `handle` (spec 002, FR-066; research.md R2, R3, R27).

Every activity goes through one order, on both delivery paths, and one that fails a step goes no
further. Step 1, that it is authentic, is its path's: a path builds an `Inbound` only from an
activity it has authenticated. The rest is here, in two calls that both paths make:

`admit`, steps 2 to 4, as the activity arrives:

2. it is from Vy's own tenant (FR-014);
3. outside production, its conversation is listed (FR-016);
4. outside production, its arrival is logged (FR-065).

`handle`, steps 5 to 9, after the path has acknowledged it:

5. it is a message; anything else is counted and left alone (FR-011);
6. it is addressed to Vy (FR-004, FR-067);
6a. as the investigator, its sender is one of Vy's users (FR-073);
7. it is claimed, by its ID in its conversation (FR-009);
8. the decline-everything switch is off; when it is on, the requester gets its notice (FR-017);
9. it is routed to a command (FR-007).

A message that is not addressed to Vy leaves a count and nothing else: it is not parsed, not
deduplicated and not written anywhere (FR-005). Only from step 7 on does an activity have a line
in the log, the `request` line with its IDs, its outcome and its times (FR-028).

Not built yet: steps 2 and 3, with the line FR-016 allows (phase 4 of spec 002); the limits on a
text's length, on requests at one time and on fixed lines (phase 4); and the rule that takes a
`messageUpdate` for its message (phase 6). Until steps 2 and 3 exist Vy runs in the local mode
alone, which skips them (FR-018), and the composition root refuses anything else.
"""

import asyncio
import time
from collections.abc import Callable
from datetime import datetime

from vy_agent.core.addressed import is_addressed
from vy_agent.core.commands import DECLINED_LINE, FAILED_LINE, Registry, no_command_line
from vy_agent.core.inbound import Admission, ConversationKind, Inbound, Kind, Outcome, Request
from vy_agent.core.once import OncePer
from vy_agent.core.ports import (
    ArrivalLog,
    ClaimResult,
    Counts,
    DeclineSwitch,
    Events,
    Replier,
    StateStore,
    Users,
)
from vy_agent.core.text import clean, leads_with_mention


def _being_cancelled() -> bool:
    """Whether the task that handles this request is itself being cancelled, as a stopping pod
    cancels what it could not finish. A cancellation that comes from anywhere else, such as
    work of a handler's own, is a failure and not an end."""
    task = asyncio.current_task()
    return task is not None and task.cancelling() > 0


def _milliseconds(seconds: float) -> int:
    return round(seconds * 1000)


def _delay_ms(sent: datetime | None, received: datetime | None) -> int | None:
    """From Teams' timestamp to the pod's receiving it. None when either is missing, or when
    one names a time zone and the other does not, so that they can't be compared."""
    if sent is None or received is None or (sent.tzinfo is None) != (received.tzinfo is None):
        return None
    return _milliseconds((received - sent).total_seconds())


class _Watched:
    """A handler's way to reply, with the moment its first send returned (FR-028)."""

    def __init__(self, replier: Replier, clock: Callable[[], float]) -> None:
        self._replier = replier
        self._clock = clock
        self.replied_tick: float | None = None

    async def send(self, text: str) -> None:
        await self._replier.send(text)
        if self.replied_tick is None:
            self.replied_tick = self._clock()


class Handling:
    """The delivery interface (FR-002): what both paths call, and nothing here knows which."""

    def __init__(
        self,
        *,
        store: StateStore,
        users: Users,
        commands: Registry,
        counts: Counts,
        events: Events,
        switch: DeclineSwitch,
        arrivals: ArrivalLog | None = None,
        handler_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
        not_a_user_lines: int = 1024,
    ) -> None:
        self._store = store
        self._users = users
        self._commands = commands
        self._counts = counts
        self._events = events
        self._switch = switch
        # The arrival log exists outside production only: as production there is none to call.
        self._arrivals = arrivals
        self._handler_seconds = handler_seconds
        self._clock = clock
        # Who was refused at step 6a and has had their line this hour: a table of a fixed size
        # in this pod's memory, which drops its oldest entry when it is full (FR-073).
        self._refused = OncePer(size=not_a_user_lines, clock=clock)

    def admit(self, inbound: Inbound) -> Admission:
        """Steps 2 to 4. It is synchronous and does nothing slow."""
        # Steps 2 and 3 are phase 4's. Until then Vy runs in the local mode alone, which skips
        # both (FR-018).
        self._counts.add("activities", type=inbound.type, admission=Admission.ADMITTED)
        if self._arrivals is not None:
            self._arrivals.arrived(inbound)
        return Admission.ADMITTED

    async def handle(self, inbound: Inbound, replier: Replier) -> Outcome:
        """Steps 5 to 9. It never raises: a failure is the outcome `failed`."""
        started = self._clock()
        watched = _Watched(replier, self._clock)
        try:
            return await self._handle(inbound, watched, started)
        except asyncio.CancelledError as error:
            if _being_cancelled():
                raise
            return self._request(inbound, Outcome.FAILED, started, watched, error=error)
        except Exception as error:  # whatever part of Vy failed, the path must not see it
            return self._request(inbound, Outcome.FAILED, started, watched, error=error)

    async def _handle(self, inbound: Inbound, replier: _Watched, started: float) -> Outcome:
        # Step 5. Until the rule of FR-054 is built, every update is an edit.
        if inbound.kind is not Kind.MESSAGE:
            edit = inbound.kind is Kind.MESSAGE_UPDATE
            return self._dropped(inbound, Outcome.EDIT if edit else Outcome.NOT_A_MESSAGE)

        # Step 6. From here back, a message leaves a count and nothing else (FR-005).
        if not is_addressed(inbound):
            return self._dropped(inbound, Outcome.UNADDRESSED)

        # Step 6a. After the addressed check, so that the count is of one thing: a person who
        # is not one of the agent's users addressed it. Before the claim, so that nothing is
        # written for them. They get no reply and no notice (FR-073).
        if not self._users.allows(inbound.sender_object_id):
            if self._refused.due(inbound.sender_id or ""):
                self._events.emit(
                    "not_a_user",
                    level="warning",
                    activity=inbound.id,
                    conversation=inbound.conversation_id,
                    requester=inbound.sender_id,
                )
            return self._dropped(inbound, Outcome.NOT_A_USER)

        # Step 7. An activity with no ID can't be claimed, so it is dropped (data-model.md,
        # `Inbound.id`).
        if inbound.id is None:
            self._dropped(inbound, Outcome.NO_ID)
            return self._request(inbound, Outcome.NO_ID, started, replier)
        if not await self._claim(inbound.conversation_id, inbound.id):
            self._counts.add("duplicates")
            return self._request(inbound, Outcome.DUPLICATE, started, replier)

        # Step 8.
        if self._switch.declining():
            failure = await self._say(replier, DECLINED_LINE)
            return self._request(inbound, Outcome.DECLINED, started, replier, error=failure)

        # Step 9. Only now is the text read. The word after Vy's mention selects the command,
        # so where a mention is needed it must come first; the one-on-one chat needs none.
        mentions, quoted = inbound.own_mention_texts, inbound.quoted_ids
        named = inbound.conversation_kind is ConversationKind.ONE_ON_ONE or leads_with_mention(
            inbound.text, own_mention_texts=mentions, quoted_ids=quoted
        )
        text = clean(inbound.text, own_mention_texts=mentions, quoted_ids=quoted)
        route = self._commands.route(text) if named else None
        if route is None:
            failure = await self._say(replier, no_command_line(self._commands.names))
            return self._request(inbound, Outcome.NO_COMMAND, started, replier, error=failure)
        request = Request(
            activity_id=inbound.id,
            requester_id=inbound.sender_id or "",
            conversation_id=inbound.conversation_id,
            conversation_kind=inbound.conversation_kind,
            text=route.rest,
            requester_object_id=inbound.sender_object_id,
        )
        try:
            async with asyncio.timeout(self._handler_seconds):
                await route.handler(request, replier)
        except (Exception, asyncio.CancelledError) as error:  # a handler may fail in any way
            if isinstance(error, asyncio.CancelledError) and _being_cancelled():
                raise
            self._counts.add("handler_failures", error=type(error).__name__)
            # The requester gets the fixed error, with no detail. If that can't be sent
            # either, the failure on record is still the handler's.
            await self._say(replier, FAILED_LINE)
            return self._request(
                inbound, Outcome.FAILED, started, replier, command=route.name, error=error
            )
        return self._request(inbound, Outcome.HANDLED, started, replier, command=route.name)

    async def _claim(self, conversation_id: str, activity_id: str) -> bool:
        """Whether this pod handles the activity. Only another pod's claim says no: the store's
        fallback is the store's own (FR-010), and whatever still reaches the core as no answer
        is handled, since an answer twice is the better failure than none."""
        try:
            result = await self._store.claim(conversation_id, activity_id)
        except Exception:  # a store may fail in any way
            return True
        return result is not ClaimResult.ALREADY_CLAIMED

    async def _say(self, replier: _Watched, line: str) -> Exception | None:
        """Sends one of Vy's fixed lines. Returns what kept it from being sent, if anything."""
        try:
            await replier.send(line)
        except Exception as error:  # a send may fail in any way, and `handle` never raises
            return error
        return None

    def _dropped(self, inbound: Inbound, outcome: Outcome) -> Outcome:
        """The one trace of an activity that goes no further: a count, with no ID."""
        self._counts.add("dropped", reason=outcome, type=inbound.type)
        return outcome

    def _request(
        self,
        inbound: Inbound,
        outcome: Outcome,
        started: float,
        replier: _Watched,
        *,
        command: str | None = None,
        error: BaseException | None = None,
    ) -> Outcome:
        """Counts a request and writes its line: IDs, the outcome and the times, and of a
        failure its type, never its text (FR-028)."""
        if command is None:
            self._counts.add("requests", outcome=outcome)
        else:
            self._counts.add("requests", outcome=outcome, command=command)
        received, replied = inbound.received_tick, replier.replied_tick
        self._events.emit(
            "request",
            level="error" if outcome is Outcome.FAILED else "info",
            activity=inbound.id,
            conversation=inbound.conversation_id,
            requester=inbound.sender_id,
            outcome=outcome,
            command=command,
            # The path acknowledges and then starts `handle`, so its start is the
            # acknowledgement as the core sees it.
            ack_ms=None if received is None else _milliseconds(started - received),
            reply_ms=(
                None if received is None or replied is None else _milliseconds(replied - received)
            ),
            delay_ms=_delay_ms(inbound.timestamp, inbound.received_at),
            error=None if error is None else type(error).__name__,
        )
        return outcome
