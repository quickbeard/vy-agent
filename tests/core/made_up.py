"""Made-up activities as the core sees them, for the core's tests. Every ID here is invented."""

from datetime import UTC, datetime

from vy_agent.core.inbound import ConversationKind, Inbound, Kind, SenderKind

VY = "28:11111111-1111-4111-8111-111111111111"
ANOTHER_BOT = "28:99999999-9999-4999-8999-999999999999"
PERSON = "29:1abcDEF-made-up-user_id-with:colon"
SOMEONE_ELSE = "29:1ghiJKL-another-made-up_id"
ANALYST = "aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa"
GROUP_CHAT = "19:0123456789abcdef0123456789abcdef@thread.v2"
ANOTHER_CHAT = "19:fedcba9876543210fedcba9876543210@thread.v2"
ONE_ON_ONE = "a:1made-up-one-on-one-conversation"
MENTION = "<at>Vy</at>"
SENT_AT = datetime(2026, 12, 31, 3, 0, 0, tzinfo=UTC)


def group_message(text: str = f"{MENTION} echo hello", **changes: object) -> Inbound:
    """A person's message in a group chat. As it stands it mentions Vy."""
    fields: dict[str, object] = {
        "kind": Kind.MESSAGE,
        "type": "message",
        "id": "1798150291475",
        "conversation_id": GROUP_CHAT,
        "conversation_kind": ConversationKind.GROUP_CHAT,
        "sender_kind": SenderKind.PERSON,
        "sender_id": PERSON,
        "sender_object_id": ANALYST,
        "recipient_id": VY,
        "mentioned_ids": (VY,),
        "own_mention_texts": (MENTION,),
        "text": text,
        "timestamp": SENT_AT,
        "created_at": SENT_AT,
    }
    return Inbound(**{**fields, **changes})  # pyright: ignore[reportArgumentType]  # fields by name


def unaddressed_message(text: str = "lunch at noon?", **changes: object) -> Inbound:
    """A person's message in a group chat that mentions no one."""
    return group_message(text, **{"mentioned_ids": (), "own_mention_texts": (), **changes})


def one_on_one_message(text: str = "echo hello", **changes: object) -> Inbound:
    """A person's message in their one-on-one chat with Vy, which needs no mention."""
    fields: dict[str, object] = {
        "conversation_id": ONE_ON_ONE,
        "conversation_kind": ConversationKind.ONE_ON_ONE,
        "mentioned_ids": (),
        "own_mention_texts": (),
    }
    return group_message(text, **{**fields, **changes})
