"""The addressed check (FR-004, FR-067; data-model.md `Inbound.mentioned_ids`,
`Inbound.sender_kind`)."""

from tests.core.made_up import (
    ANOTHER_BOT,
    SOMEONE_ELSE,
    VY,
    group_message,
    one_on_one_message,
    unaddressed_message,
)
from vy_agent.core.addressed import is_addressed
from vy_agent.core.inbound import ConversationKind, SenderKind


def test_a_mention_entity_with_vys_id_addresses_vy() -> None:
    assert is_addressed(group_message())


def test_a_group_message_that_mentions_no_one_is_not_addressed() -> None:
    assert not is_addressed(unaddressed_message())


def test_text_that_only_reads_like_a_mention_does_not_count() -> None:
    # Typed or pasted: the words are there, and no entity names Vy.
    for text in ("@Vy echo hello", "<at>Vy</at> echo hello", "Vy, echo hello"):
        assert not is_addressed(unaddressed_message(text))


def test_a_mention_of_someone_else_alone_does_not_address_vy() -> None:
    assert not is_addressed(group_message(mentioned_ids=(SOMEONE_ELSE, ANOTHER_BOT)))


def test_several_mentions_with_vy_among_them_address_vy() -> None:
    assert is_addressed(group_message(mentioned_ids=(SOMEONE_ELSE, VY, ANOTHER_BOT)))
    assert is_addressed(group_message(mentioned_ids=(VY, VY)))


def test_a_mention_that_is_not_first_still_addresses_vy() -> None:
    assert is_addressed(group_message("hello <at>Vy</at> echo this"))


def test_in_the_one_on_one_chat_every_message_is_addressed() -> None:
    assert is_addressed(one_on_one_message())
    assert is_addressed(one_on_one_message("anything at all"))


def test_a_sender_that_is_an_app_never_addresses_vy() -> None:
    # Whatever it mentions, and in the one-on-one chat too (FR-067). Vy's own posts are such.
    assert not is_addressed(group_message(sender_kind=SenderKind.APP))
    assert not is_addressed(one_on_one_message(sender_kind=SenderKind.APP))
    assert not is_addressed(group_message(sender_kind=SenderKind.APP, sender_id=VY))


def test_a_meeting_chat_needs_a_mention_as_a_group_chat_does() -> None:
    meeting = ConversationKind.MEETING_CHAT
    assert is_addressed(group_message(conversation_kind=meeting))
    assert not is_addressed(unaddressed_message(conversation_kind=meeting))


def test_with_no_id_of_its_own_vy_is_named_by_no_mention() -> None:
    # An activity that says nothing of its recipient can't mention it.
    assert not is_addressed(group_message(recipient_id=None))
    assert not is_addressed(group_message(recipient_id=None, mentioned_ids=()))
