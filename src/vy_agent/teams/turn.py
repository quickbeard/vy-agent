"""The turn function, and the way a handler replies (spec 002, research.md R3, R4;
contracts/commands.md).

A delivery path calls one turn function for each activity it has authenticated. It builds the
`Inbound`, runs `admit`, and hands back what the path needs to acknowledge and, after that, to
start `handle`. Both paths call the same function.

Vy uses the Agents SDK's adapter and connector for what goes out, and not for what comes in. Run
through the adapter, an inbound activity has a connector client built for it before any function
of Vy's is called: its reply address would be checked, and a refusal counted and logged, before
the tenant check of step 2, which FR-066 forbids. So the path reads the activity itself, and the
adapter is used where it is needed: to send.

A handler replies after its activity was acknowledged, so a reply is a proactive send: the
adapter continues the conversation from its reference, which is kept in memory until the
handler's task ends and nowhere else. A reply is plain text. Its text format says so, since Teams
renders a bot's text as Markdown unless told otherwise, and it carries no entities and no
attachments, so what a person typed can't come back as a link, a picture, a mention or a card.

The SDK's own HTTP adapter sets an error handler that posts an exception's text into the chat.
Vy's adapter is not built on it, and sets one that posts nothing (FR-012).
"""

from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from microsoft_agents.activity import Activity, ConversationReference
from microsoft_agents.hosting.core import ChannelServiceAdapter
from microsoft_agents.hosting.core.turn_context import TurnContext

from vy_agent.core.inbound import Admission, Arrival, Outcome
from vy_agent.core.ports import Handling
from vy_agent.outbound.reply import ReplyClients
from vy_agent.teams.inbound import to_inbound

_INVOKE = "invoke"
_PLAIN = "plain"


async def _post_nothing(context: TurnContext, error: Exception) -> None:
    """The adapter's error handler. A send that failed is the caller's to hear of: it is raised
    again, and nothing is posted to the chat."""
    del context
    raise error


class _Adapter(ChannelServiceAdapter):
    """The Agents SDK's adapter, on Vy's own reply clients."""

    def __init__(self, clients: ReplyClients) -> None:
        super().__init__(clients)
        self.on_turn_error = _post_nothing


class NoReplyAddressError(Exception):
    """A reply can't be sent: the activity carried no reply address, or not what one needs."""

    def __init__(self) -> None:
        super().__init__("no reply address")


def _reference(activity: Activity) -> ConversationReference | None:
    """Where a reply to this activity goes, or None for an activity that does not say.

    Whether a reply can be sent is a reply's matter and not the turn's: an activity that lacks
    what one needs is still acknowledged and handled, and almost none is ever replied to. The
    reference names the base channel, since for a channel ID with a part after the colon the
    SDK puts an entity on what goes out, and a reply carries none.
    """
    try:
        return activity.get_conversation_reference(force_base_channel=True)
    except Exception:  # the SDK's model refuses a reference it can't build
        return None


class TeamsReplier:
    """`Replier` for one activity: plain text, to the conversation the activity came from."""

    def __init__(
        self, adapter: ChannelServiceAdapter, app_id: str, reference: ConversationReference | None
    ) -> None:
        self._adapter = adapter
        self._app_id = app_id
        self._reference = reference

    async def send(self, text: str) -> None:
        if self._reference is None:
            raise NoReplyAddressError
        message = Activity(type="message", text=text, text_format=_PLAIN)

        async def post(context: TurnContext) -> None:
            await context.send_activity(message)

        continuation = self._reference.get_continuation_activity()
        # The SDK gives a continuation an ID of its own making, which a reply would then name as
        # the message it answers. It answers the request, as a reply inside a turn does.
        continuation.id = self._reference.activity_id
        await self._adapter.continue_conversation(self._app_id, continuation, post)


@dataclass(frozen=True, slots=True)
class Turn:
    """What a path needs of one activity: how to acknowledge it, and what to start after."""

    admission: Admission
    # An invoke is answered by its path with "not implemented" (the spec's assumptions).
    invoke: bool
    activity_id: str | None
    # `handle` for this activity, to be started as a tracked task once the path has
    # acknowledged. None for an activity that was not admitted, which goes no further.
    handle: Callable[[], Coroutine[Any, Any, Outcome]] | None


class Teams:
    """Teams as a channel: an activity in, and replies out."""

    def __init__(self, *, handling: Handling, clients: ReplyClients, app_id: str) -> None:
        self._handling = handling
        self._adapter = _Adapter(clients)
        self._app_id = app_id

    def turn(
        self,
        activity: Activity,
        *,
        arrival: Arrival,
        received_at: datetime | None = None,
        received_tick: float | None = None,
    ) -> Turn:
        """The turn function. It is synchronous and does nothing slow: steps 2 to 4 of the
        order of checks, through `admit`. Raises NotAnActivityError for an activity with no type
        or no conversation."""
        inbound = to_inbound(
            activity, arrival=arrival, received_at=received_at, received_tick=received_tick
        )
        invoke = inbound.type == _INVOKE
        admission = self._handling.admit(inbound)
        if admission is not Admission.ADMITTED:
            return Turn(admission, invoke, inbound.id, None)
        replier = TeamsReplier(self._adapter, self._app_id, _reference(activity))
        return Turn(admission, invoke, inbound.id, lambda: self._handling.handle(inbound, replier))
