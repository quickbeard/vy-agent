"""The Teams adapter: the Agents SDK's `Activity` becomes Vy's own `Inbound` (spec 002,
research.md R2; data-model.md, `Inbound`).

The core never sees an SDK object. What it needs of an activity is read here, once, into a value
that does not change, and every rule about what Teams sends is in this file: who is a person and
who is an app, which conversation is the one-on-one chat, which mention is Vy's.

An activity with no type or no conversation is refused before an `Inbound` exists.
"""

import logging
from collections.abc import Mapping
from datetime import datetime
from urllib.parse import urlsplit

from microsoft_agents.activity import Activity

from vy_agent.core.inbound import Arrival, ConversationKind, Inbound, Kind, SenderKind

_KINDS = {"message": Kind.MESSAGE, "messageUpdate": Kind.MESSAGE_UPDATE}
# What Teams calls the one-on-one chat. Any other conversation needs a mention, as a group chat
# does: only this one takes every message as addressed, so nothing is taken for it by default.
_ONE_ON_ONE = "personal"
# How a sender is marked as a bot: by its role, or by the start Teams gives a bot's ID, where a
# person's begins `29:`. The roles are compared in lower case: a bot's, a skill's, and the SDK's
# two for an agent's own identity.
_BOT_ROLES = frozenset({"bot", "agent", "skill", "agenticuser", "agenticappinstance"})
_BOT_ID_START = "28:"
# Where the SDK's model reports a body it refuses, with what the body held.
_SDK_LOG = logging.getLogger(Activity.__module__)


class NotAnActivityError(Exception):
    """What arrived is not an activity Vy can take: it has no type or no conversation, or it
    is not an activity at all. The error shows nothing of what arrived."""

    def __init__(self) -> None:
        super().__init__("not an activity")


def parse(body: object) -> Activity:
    """The SDK's activity for a JSON body, or NotAnActivityError.

    A body that is refused is a rejection, and before step 2 of the order of checks a
    rejection is a count and nothing else (FR-066). The SDK's model reports a body it refuses
    through `logging`, with what the body held. So the type and the conversation are looked at
    here first, and the model's own report is kept out of the log for the time it reads the
    body: that is one call with no pause in it, so nothing else's line is lost.
    """
    if not isinstance(body, Mapping):
        raise NotAnActivityError
    kind, conversation = body.get("type"), body.get("conversation")
    if not (isinstance(kind, str) and kind.strip()):
        raise NotAnActivityError
    if not isinstance(conversation, Mapping):
        raise NotAnActivityError
    conversation_id = conversation.get("id")
    if not (isinstance(conversation_id, str) and conversation_id.strip()):
        raise NotAnActivityError
    was_disabled = _SDK_LOG.disabled
    _SDK_LOG.disabled = True
    try:
        return Activity.model_validate(body)
    except Exception:  # pydantic's error quotes the input it refused
        raise NotAnActivityError from None
    finally:
        _SDK_LOG.disabled = was_disabled


def _text(value: object) -> str | None:
    """A field that must be text to count: itself without surrounding white space, or None."""
    return value.strip() or None if isinstance(value, str) else None


def _lower(value: object) -> str | None:
    text = _text(value)
    return text.lower() if text else None


def _tenant(activity: Activity) -> str | None:
    """The tenant the activity names, in lower case. Teams names it in two places. An activity
    that names two different tenants names none: which it is from can't be known."""
    named = {_lower(activity.conversation.tenant_id)}
    data = activity.channel_data
    if isinstance(data, Mapping):
        tenant = data.get("tenant")
        named.add(_lower(tenant.get("id")) if isinstance(tenant, Mapping) else None)
    named.discard(None)
    return named.pop() if len(named) == 1 else None


def _reply_host(address: object) -> str | None:
    """The host of the activity's reply address, in lower case. Whether Vy may reply there is
    checked before any reply (FR-019), and not here."""
    try:
        return urlsplit(address).hostname if isinstance(address, str) else None
    except ValueError:
        return None


def _quoted_id(entity: object) -> str | None:
    """The ID of the message a quoted-reply entity quotes. The SDK has no model for this
    entity, and keeps its one field as an extra under a name of its own spelling."""
    extras = getattr(entity, "model_extra", None) or {}
    quoted = extras.get("quoted_reply", extras.get("quotedReply"))
    return _text(quoted.get("messageId")) if isinstance(quoted, Mapping) else None


def to_inbound(
    activity: Activity,
    *,
    arrival: Arrival | None = None,
    received_at: datetime | None = None,
    received_tick: float | None = None,
) -> Inbound:
    """Vy's own picture of one activity. The path says where and when it arrived."""
    kind = _text(activity.type)
    conversation = activity.conversation
    conversation_id = _text(conversation.id) if conversation is not None else None
    if kind is None or conversation_id is None:
        raise NotAnActivityError

    sender = activity.from_property
    sender_id = _text(sender.id) if sender is not None else None
    object_id = _lower(sender.aad_object_id) if sender is not None else None
    role = _lower(sender.role) if sender is not None else None
    # A person carries a directory object ID and is not marked as a bot; anything else is an
    # app (data-model.md, `Inbound.sender_kind`). A message that an automation posts with a
    # person's account carries that person's ID, and is that person's. A sender with no ID of
    # its own is an app too: a request is traced by its requester's ID, and has to have one.
    marked_as_bot = role in _BOT_ROLES or (sender_id or "").startswith(_BOT_ID_START)
    person = object_id is not None and sender_id is not None and not marked_as_bot

    recipient_id = _text(activity.recipient.id) if activity.recipient is not None else None
    mentioned: list[str] = []
    own_texts: list[str] = []
    others_texts: set[str] = set()
    quoted: list[str] = []
    for entity in activity.entities or []:
        entity_type = str(getattr(entity.type, "value", entity.type))
        if entity_type == "mention":
            account = getattr(entity, "mentioned", None)
            mentioned_id = _text(getattr(account, "id", None))
            if mentioned_id is None:
                continue  # a mention that names no one mentions no one
            mentioned.append(mentioned_id)
            mention_text = getattr(entity, "text", None)
            if not (isinstance(mention_text, str) and mention_text):
                continue
            if mentioned_id == recipient_id:
                own_texts.append(mention_text)
            else:
                others_texts.add(mention_text)
        elif entity_type == "quotedReply":
            quoted_id = _quoted_id(entity)
            if quoted_id is not None:
                quoted.append(quoted_id)

    # A person may be named as the bot is. Which run of the same characters is whose can't be
    # told in the text, so a text that another account's mention shares is not taken for Vy's:
    # Vy is mentioned all the same, and no word is then read as the one after its mention.
    own_texts = [text for text in own_texts if text not in others_texts]

    message_kind = _KINDS.get(kind, Kind.OTHER)
    timestamp = activity.timestamp if isinstance(activity.timestamp, datetime) else None
    return Inbound(
        kind=message_kind,
        type=kind,
        id=_text(activity.id),
        conversation_id=conversation_id,
        conversation_kind=(
            ConversationKind.ONE_ON_ONE
            if conversation.conversation_type == _ONE_ON_ONE
            else ConversationKind.GROUP_CHAT
        ),
        tenant_id=_tenant(activity),
        sender_id=sender_id,
        sender_object_id=object_id if person else None,
        sender_kind=SenderKind.PERSON if person else SenderKind.APP,
        recipient_id=recipient_id,
        mentioned_ids=tuple(mentioned),
        own_mention_texts=tuple(own_texts),
        quoted_ids=tuple(quoted),
        text=activity.text if isinstance(activity.text, str) else "",
        # For a message, Teams' timestamp is when it was created. For an update, the creation
        # time is the message's ID read as milliseconds, which the update rule of phase 6 adds
        # (research.md, R12); until then an update carries none, and is an edit.
        created_at=timestamp if message_kind is Kind.MESSAGE else None,
        timestamp=timestamp,
        reply_host=_reply_host(activity.service_url),
        arrival=arrival,
        received_at=received_at,
        received_tick=received_tick,
    )
