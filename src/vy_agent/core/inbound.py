"""Vy's own picture of one activity, and what becomes of it.

The Teams adapter builds an `Inbound` from the channel SDK's activity, and it is the only form the
core sees (specs/002-bot-foundation/research.md, R2). The fields and their rules are those of
`specs/002-bot-foundation/data-model.md`: `Inbound.kind`, `Inbound.conversation_kind`,
`Inbound.sender_kind` and `Inbound.created_at` are defined there, with `Admission` and `Outcome`.

An `Inbound` lives as long as its activity is being handled. Its `text` is content: it is held in
memory and is never logged or stored.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum


class Kind(StrEnum):
    """What an activity is to Vy (data-model.md, `Inbound.kind`)."""

    MESSAGE = "message"
    MESSAGE_UPDATE = "message_update"
    OTHER = "other"


class ConversationKind(StrEnum):
    """Where an activity came from (data-model.md, `Inbound.conversation_kind`).

    `MEETING_CHAT` is not produced until the rule that tells a meeting chat from a group chat is
    fixed from the walking skeleton's record (FR-034).
    """

    ONE_ON_ONE = "one_on_one"
    GROUP_CHAT = "group_chat"
    MEETING_CHAT = "meeting_chat"


class SenderKind(StrEnum):
    """Who sent an activity (data-model.md, `Inbound.sender_kind`). `APP` covers bots, Vy included."""

    PERSON = "person"
    APP = "app"


class Admission(StrEnum):
    """The result of steps 2 to 4 of the order of checks (data-model.md, `Admission`)."""

    ADMITTED = "admitted"
    OTHER_TENANT = "other_tenant"
    NO_TENANT = "no_tenant"
    UNLISTED = "unlisted"


class Outcome(StrEnum):
    """The result of steps 5 to 9 of the order of checks, with step 6a (data-model.md,
    `Outcome`)."""

    NOT_A_MESSAGE = "not_a_message"
    EDIT = "edit"
    UNADDRESSED = "unaddressed"
    NOT_A_USER = "not_a_user"
    NO_ID = "no_id"
    DUPLICATE = "duplicate"
    DECLINED = "declined"
    TOO_LONG = "too_long"
    BUSY = "busy"
    NO_COMMAND = "no_command"
    HANDLED = "handled"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class Arrival:
    """Where an activity arrived, for the arrival log alone. Nothing after `admit` reads it."""

    path: str
    envelope_id: str | None = None
    connection: str | None = None
    region: str | None = None


@dataclass(frozen=True, slots=True)
class Inbound:
    """One activity, as the core sees it."""

    kind: Kind
    type: str
    conversation_id: str
    conversation_kind: ConversationKind
    sender_kind: SenderKind
    id: str | None = None
    tenant_id: str | None = None
    sender_id: str | None = None
    # The sender's directory object ID, in lower case: what the investigator's list of users
    # holds (FR-073). In this feature it is in no log, count or shared state.
    sender_object_id: str | None = field(default=None, repr=False)
    recipient_id: str | None = None
    mentioned_ids: tuple[str, ...] = ()
    own_mention_texts: tuple[str, ...] = ()
    quoted_ids: tuple[str, ...] = ()
    text: str = field(default="", repr=False)
    created_at: datetime | None = None
    timestamp: datetime | None = None
    reply_host: str | None = None
    arrival: Arrival | None = None
    # When the pod received it, set by the path: by the pod's clock, for the delay since Teams'
    # timestamp, and as a reading of its monotonic clock, for the times of FR-028.
    received_at: datetime | None = None
    received_tick: float | None = None


@dataclass(frozen=True, slots=True)
class Request:
    """What a command's handler is given (FR-008): who asked, where, and the text after the
    command word, unparsed."""

    activity_id: str
    requester_id: str
    conversation_id: str
    conversation_kind: ConversationKind
    text: str = field(repr=False)
    # `Inbound.sender_object_id`, for a handler that must check who asked a second time. A
    # handler compares it; in this feature nothing writes it to a log, a count or shared state.
    requester_object_id: str | None = field(default=None, repr=False)
