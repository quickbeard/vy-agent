"""The interfaces the core calls and offers.

The core imports no channel SDK, transport or vendor client (constitution principle III), so what
it needs of them it asks for here, and the adapters beside it implement these. The delivery
interface and the registration of commands are in
`specs/002-bot-foundation/contracts/commands.md`, the store's operations in
`contracts/shared-state.md`.
"""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from vy_agent.core.inbound import Admission, Inbound, Outcome, Request

# --- what the core asks of its adapters


class ClaimResult(StrEnum):
    """What a claim on an activity came to."""

    CLAIMED = "claimed"
    ALREADY_CLAIMED = "already_claimed"
    UNAVAILABLE = "unavailable"


class StateStore(Protocol):
    """The metadata pods share. Every record expires, and none is content."""

    async def claim(self, conversation_id: str, activity_id: str) -> ClaimResult:
        """Claims one activity, known by its ID in its conversation, in one atomic step (FR-009)."""
        ...


class SwitchState(StrEnum):
    """The decline-everything switch, as one pod knows it (data-model.md)."""

    OFF = "off"
    ON = "on"
    INVALID = "invalid"
    UNREAD = "unread"
    STALE = "stale"
    NONE = "none"


class DeclineSwitch(Protocol):
    """The switch that makes Vy decline every request (FR-017)."""

    def state(self) -> SwitchState: ...

    def declining(self) -> bool:
        """Whether a request gets the notice now."""
        ...


class Users(Protocol):
    """Whether a sender is one of the agent's users (FR-073). The investigator's answers from
    its list; the assistant's, and the local mode's, pass everyone."""

    def allows(self, sender_object_id: str | None) -> bool: ...


class Counts(Protocol):
    """Numbers since the pod started. A label's value is a short word, never an ID."""

    def add(self, name: str, amount: float = 1, /, **labels: str) -> None: ...


class Events(Protocol):
    """Vy's log: an event's name and listed fields, none of them content."""

    def emit(self, event: str, **fields: object) -> None: ...


class ArrivalLog(Protocol):
    """The log of each activity as it arrives. It exists outside production only (FR-065)."""

    def arrived(self, inbound: Inbound) -> None: ...

    def unlisted(self, conversation_id: str) -> None:
        """The one line FR-016 allows for an addressed message from an unlisted conversation."""
        ...


class Replier(Protocol):
    """A handler's way to reply: plain text, to the conversation the request came from."""

    async def send(self, text: str) -> None: ...


# --- what the core offers

Handler = Callable[[Request, Replier], Awaitable[None]]


class Commands(Protocol):
    """Where a feature registers a command, with no change to delivery or the guards (FR-008)."""

    def register(self, name: str, handler: Handler) -> None: ...


class Handling(Protocol):
    """The delivery interface (FR-002). Both paths call both, and nothing behind knows which."""

    def admit(self, inbound: Inbound) -> Admission:
        """Steps 2 to 4 of the order of checks: synchronous, and nothing slow."""
        ...

    async def handle(self, inbound: Inbound, replier: Replier) -> Outcome:
        """Steps 5 to 9, with step 6a between the addressed check and the claim. It never
        raises: a failure is the outcome `failed`."""
        ...


@dataclass(frozen=True, slots=True)
class Readiness:
    """Whether a pod can take messages now, and the states behind the answer. No content."""

    ready: bool
    states: Mapping[str, object] = field(default_factory=dict)


class Delivery(Protocol):
    """One delivery path. A third, such as a relay, is a third implementation."""

    async def start(self, handling: Handling) -> None:
        """Returns once the path can take activities, or stands by."""
        ...

    async def stop(self, budget: float) -> None:
        """The path's part of the stop sequence, inside `budget` seconds."""
        ...

    def readiness(self) -> Readiness:
        """Computed from state when asked, never from a timer."""
        ...
