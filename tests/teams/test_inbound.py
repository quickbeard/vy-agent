"""The Teams adapter: an activity becomes Vy's own `Inbound` (R2; data-model.md
`Inbound.sender_kind`, `Inbound.sender_object_id`, `Inbound.conversation_kind`,
`Inbound.created_at`)."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from tests.conftest import CapturedLog
from tests.teams.made_up import (
    ANALYST,
    ANOTHER_BOT,
    GROUP_CHAT,
    MENTION,
    MESSAGE_ID,
    ONE_ON_ONE,
    PERSON,
    SOMEONE_ELSE,
    TENANT,
    VY,
    group_message,
    mention_of,
    one_on_one_message,
    other_activity,
    quoted_message,
    quoted_reply,
)
from vy_agent.core.addressed import is_addressed
from vy_agent.core.inbound import Arrival, ConversationKind, Inbound, Kind, SenderKind
from vy_agent.teams.inbound import NotAnActivityError, parse, to_inbound

FIXTURES = Path(__file__).parent / "fixtures"


def _inbound(body: Any) -> Inbound:
    return to_inbound(parse(body))


def _recorded(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


# --- each made-up activity becomes the `Inbound` the data model describes


def test_a_group_message_that_mentions_vy() -> None:
    inbound = _inbound(group_message("echo hello"))
    assert inbound == Inbound(
        kind=Kind.MESSAGE,
        type="message",
        id=MESSAGE_ID,
        conversation_id=GROUP_CHAT,
        conversation_kind=ConversationKind.GROUP_CHAT,
        tenant_id=TENANT,
        sender_id=PERSON,
        sender_object_id=ANALYST,
        sender_kind=SenderKind.PERSON,
        recipient_id=VY,
        mentioned_ids=(VY,),
        own_mention_texts=(MENTION,),
        quoted_ids=(),
        text=f"{MENTION} echo hello",
        created_at=datetime(2026, 12, 31, 3, 0, 0, 250000, tzinfo=UTC),
        timestamp=datetime(2026, 12, 31, 3, 0, 0, 250000, tzinfo=UTC),
        reply_host="smba.trafficmanager.net",
    )
    assert is_addressed(inbound)


def test_a_group_message_that_mentions_no_one() -> None:
    inbound = _inbound(group_message("lunch at noon?", mention=False))
    assert (inbound.mentioned_ids, inbound.own_mention_texts) == ((), ())
    assert inbound.text == "lunch at noon?"
    assert not is_addressed(inbound)


def test_a_message_in_the_one_on_one_chat() -> None:
    inbound = _inbound(one_on_one_message("echo hello"))
    assert inbound.conversation_kind is ConversationKind.ONE_ON_ONE
    assert inbound.conversation_id == ONE_ON_ONE
    assert inbound.mentioned_ids == ()
    assert is_addressed(inbound)


def test_a_reply_that_quotes_another_message() -> None:
    inbound = _inbound(quoted_message("echo hello", quoted_id="1798150200000"))
    assert inbound.quoted_ids == ("1798150200000",)
    assert inbound.text == f'<quoted messageId="1798150200000"></quoted>{MENTION} echo hello'
    # The text alone is read: never the HTML, never the quote's preview (FR-006).
    assert "quoted words" not in inbound.text


def test_several_mentions_and_only_vys_own_texts() -> None:
    body = group_message("echo hello")
    body["entities"] += [
        mention_of(SOMEONE_ELSE, "Someone Else"),
        mention_of(ANOTHER_BOT, "Another Bot"),
        {**mention_of(), "text": "<at>Vy (again)</at>"},
    ]
    inbound = _inbound(body)
    assert inbound.mentioned_ids == (VY, SOMEONE_ELSE, ANOTHER_BOT, VY)
    assert inbound.own_mention_texts == (MENTION, "<at>Vy (again)</at>")


def test_a_text_that_another_accounts_mention_shares_is_not_taken_for_vys() -> None:
    # A person may be named as the bot is. Which run of the same characters is whose can't be
    # told in the text, so neither is taken for Vy's: Vy is still mentioned, and no word is
    # then read as coming after its mention.
    body = group_message("echo hello")
    body["entities"].insert(0, mention_of(SOMEONE_ELSE, "Vy"))
    inbound = _inbound(body)
    assert inbound.mentioned_ids == (SOMEONE_ELSE, VY)
    assert inbound.own_mention_texts == ()
    assert is_addressed(inbound)


def test_a_mention_of_vy_with_no_text_still_mentions_it_and_gives_no_text() -> None:
    body = group_message("echo hello", mention=False)
    body["entities"].append({"type": "mention", "mentioned": {"id": VY, "name": "Vy"}})
    inbound = _inbound(body)
    assert inbound.mentioned_ids == (VY,)
    assert inbound.own_mention_texts == ()
    assert is_addressed(inbound)


def test_a_mention_of_another_account_with_a_text_of_its_own_changes_nothing() -> None:
    body = group_message("echo hello")
    body["entities"].insert(0, mention_of(SOMEONE_ELSE, "Vy the Second"))
    assert _inbound(body).own_mention_texts == (MENTION,)


def test_a_mention_entity_that_names_no_one_is_no_mention() -> None:
    body = group_message("echo hello", mention=False)
    body["entities"] += [{"type": "mention", "text": MENTION}, {"type": "mention", "mentioned": {}}]
    inbound = _inbound(body)
    assert inbound.mentioned_ids == ()
    assert not is_addressed(inbound)


def test_several_quotes_and_a_quoted_reply_entity_with_no_id() -> None:
    body = quoted_message(quoted_id="1798150200000")
    body["entities"] += [
        quoted_reply("1798150211111"),
        {"type": "quotedReply"},
        {"type": "quotedReply", "quotedReply": {"preview": "no ID"}},
        {"type": "quotedReply", "quotedReply": {"messageId": 1798150222222}},
    ]
    assert _inbound(body).quoted_ids == ("1798150200000", "1798150211111")


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        ("message", Kind.MESSAGE),
        ("messageUpdate", Kind.MESSAGE_UPDATE),
        ("conversationUpdate", Kind.OTHER),
        ("installationUpdate", Kind.OTHER),
        ("messageReaction", Kind.OTHER),
        ("messageDelete", Kind.OTHER),
        ("invoke", Kind.OTHER),
    ],
)
def test_an_activitys_kind_and_the_type_as_teams_names_it(kind: str, expected: Kind) -> None:
    inbound = _inbound(other_activity(kind))
    assert (inbound.kind, inbound.type) == (expected, kind)


def test_an_activity_with_no_id_has_none() -> None:
    assert _inbound(group_message(message_id=None)).id is None


def test_a_message_with_no_text_has_an_empty_one() -> None:
    body = group_message()
    del body["text"]
    assert _inbound(body).text == ""


# --- the sender: a person or an app, and the directory object ID


def test_the_senders_directory_object_id_is_read_in_lower_case() -> None:
    body = group_message()
    body["from"]["aadObjectId"] = ANALYST.upper()
    inbound = _inbound(body)
    assert inbound.sender_object_id == ANALYST
    assert inbound.sender_kind is SenderKind.PERSON


def test_a_sender_that_carries_no_directory_object_id_is_an_app() -> None:
    body = group_message()
    del body["from"]["aadObjectId"]
    inbound = _inbound(body)
    assert inbound.sender_object_id is None
    assert inbound.sender_kind is SenderKind.APP
    assert not is_addressed(inbound)


@pytest.mark.parametrize(
    "role", ["bot", "agent", "skill", "Bot", "agenticUser", "agenticAppInstance"]
)
def test_a_sender_marked_as_a_bot_is_an_app_whatever_else_it_carries(role: str) -> None:
    body = group_message()
    body["from"]["role"] = role
    inbound = _inbound(body)
    assert inbound.sender_kind is SenderKind.APP
    # An app has no directory object ID as far as the core is told.
    assert inbound.sender_object_id is None


def test_a_sender_whose_id_is_a_bots_is_an_app() -> None:
    # Vy's own post, were Teams to send it back, and any other bot's.
    for bot in (VY, ANOTHER_BOT):
        body = group_message()
        body["from"] = {"id": bot, "name": "A Bot", "aadObjectId": ANALYST}
        inbound = _inbound(body)
        assert inbound.sender_kind is SenderKind.APP
        assert inbound.sender_object_id is None
        assert not is_addressed(inbound)


def test_a_person_marked_as_a_user_is_a_person() -> None:
    body = group_message()
    body["from"]["role"] = "user"
    assert _inbound(body).sender_kind is SenderKind.PERSON


def test_a_sender_with_no_id_of_its_own_is_an_app_whatever_else_it_carries() -> None:
    # A request is traced by its requester's ID, and a refused sender is logged by it: a
    # sender with none can't be either, so it is never taken for a person.
    body = group_message()
    del body["from"]["id"]
    inbound = _inbound(body)
    assert (inbound.sender_id, inbound.sender_object_id) == (None, None)
    assert inbound.sender_kind is SenderKind.APP
    assert not is_addressed(inbound)


def test_an_activity_with_no_sender_is_an_apps() -> None:
    body = group_message()
    del body["from"]
    inbound = _inbound(body)
    assert (inbound.sender_id, inbound.sender_object_id) == (None, None)
    assert inbound.sender_kind is SenderKind.APP


# --- fact 15: what the Agents Playground itself sends (research.md)


def test_the_playgrounds_sender_is_a_person_and_not_an_app() -> None:
    inbound = _inbound(_recorded("playground_personal_message.json"))
    assert inbound.sender_kind is SenderKind.PERSON
    assert inbound.sender_object_id == "00000000-0000-0000-0000-0000000000020"
    assert inbound.conversation_kind is ConversationKind.ONE_ON_ONE
    assert (inbound.kind, inbound.text) == (Kind.MESSAGE, "echo hello")
    assert inbound.reply_host == "localhost"
    assert is_addressed(inbound)


def test_the_playgrounds_mention_in_its_group_chat_addresses_the_bot() -> None:
    inbound = _inbound(_recorded("playground_group_mention.json"))
    assert inbound.conversation_kind is ConversationKind.GROUP_CHAT
    assert inbound.sender_kind is SenderKind.PERSON
    assert inbound.mentioned_ids == (inbound.recipient_id,)
    assert inbound.own_mention_texts == ("<at>Test Bot</at>",)
    assert is_addressed(inbound)


def test_the_playgrounds_first_activity_is_not_a_message() -> None:
    inbound = _inbound(_recorded("playground_installation_update.json"))
    assert (inbound.kind, inbound.type) == (Kind.OTHER, "installationUpdate")


# --- where: the conversation's kind and the tenant


@pytest.mark.parametrize(
    ("conversation_type", "expected"),
    [
        ("personal", ConversationKind.ONE_ON_ONE),
        ("groupChat", ConversationKind.GROUP_CHAT),
        # Anything else needs a mention, as a group chat does: only the one-on-one chat takes
        # every message as addressed, so nothing is taken for one by default.
        ("channel", ConversationKind.GROUP_CHAT),
        ("something new", ConversationKind.GROUP_CHAT),
        (None, ConversationKind.GROUP_CHAT),
    ],
)
def test_the_conversations_kind(conversation_type: str | None, expected: ConversationKind) -> None:
    body = group_message()
    if conversation_type is None:
        del body["conversation"]["conversationType"]
    else:
        body["conversation"]["conversationType"] = conversation_type
    assert _inbound(body).conversation_kind is expected


def test_the_tenant_is_the_one_the_activity_names_in_lower_case() -> None:
    body = group_message()
    body["conversation"]["tenantId"] = TENANT.upper()
    body["channelData"]["tenant"]["id"] = TENANT.upper()
    assert _inbound(body).tenant_id == TENANT


def test_the_tenant_is_read_from_either_place_that_names_it() -> None:
    body = group_message()
    del body["conversation"]["tenantId"]
    assert _inbound(body).tenant_id == TENANT
    body = group_message()
    del body["channelData"]
    assert _inbound(body).tenant_id == TENANT


def test_an_activity_that_names_no_tenant_has_none() -> None:
    body = group_message()
    del body["conversation"]["tenantId"]
    body["channelData"] = "not an object"
    assert _inbound(body).tenant_id is None


def test_an_activity_that_names_two_tenants_names_none() -> None:
    # Which of the two it is from can't be known, so it is from neither.
    body = group_message()
    body["channelData"]["tenant"]["id"] = "33333333-3333-4333-8333-333333333333"
    assert _inbound(body).tenant_id is None


# --- the reply address, the times, and where it arrived


@pytest.mark.parametrize(
    ("address", "host"),
    [
        ("https://smba.trafficmanager.net/teams/", "smba.trafficmanager.net"),
        ("https://SMBA.TrafficManager.net:443/teams", "smba.trafficmanager.net"),
        ("http://localhost:56150/_connector", "localhost"),
        ("https://user:word@reply.example.test/", "reply.example.test"),
        ("not an address", None),
        ("https://[not-a-host/", None),
    ],
)
def test_the_reply_host_is_the_host_of_the_reply_address(address: str, host: str | None) -> None:
    assert _inbound(group_message(reply_address=address)).reply_host == host


def test_an_activity_with_no_reply_address_has_no_reply_host() -> None:
    body = group_message()
    del body["serviceUrl"]
    assert _inbound(body).reply_host is None


def test_an_update_carries_its_own_timestamp_and_no_creation_time_yet() -> None:
    # The message's ID read as its creation time is the update rule's, in phase 6 (R12).
    inbound = _inbound(other_activity("messageUpdate"))
    assert inbound.timestamp == datetime(2026, 12, 31, 3, 0, 0, 250000, tzinfo=UTC)
    assert inbound.created_at is None


def test_an_activity_with_no_timestamp_has_none() -> None:
    body = group_message()
    del body["timestamp"]
    inbound = _inbound(body)
    assert (inbound.timestamp, inbound.created_at) == (None, None)


def test_the_path_says_where_and_when_it_arrived() -> None:
    arrival = Arrival(path="http")
    received = datetime(2026, 12, 31, 3, 0, 1, tzinfo=UTC)
    inbound = to_inbound(
        parse(group_message()), arrival=arrival, received_at=received, received_tick=12.5
    )
    assert (inbound.arrival, inbound.received_at, inbound.received_tick) == (
        arrival,
        received,
        12.5,
    )


# --- what is refused before an `Inbound` exists


@pytest.mark.parametrize(
    "body",
    [
        None,
        "a made-up-marker string",
        ["a", "list"],
        {},
        {"text": "made-up-marker, and no type"},
        {"type": "", "conversation": {"id": GROUP_CHAT}},
        {"type": 7, "conversation": {"id": GROUP_CHAT}},
        {"type": "message", "text": "made-up-marker, and no conversation"},
        {"type": "message", "conversation": "made-up-marker"},
        {"type": "message", "conversation": {}},
        {"type": "message", "conversation": {"id": ""}},
        {"type": "message", "conversation": {"id": GROUP_CHAT}, "timestamp": "made-up-marker"},
    ],
)
def test_what_is_not_an_activity_is_refused_and_the_error_shows_nothing_of_it(
    body: object, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(NotAnActivityError) as caught:
        parse(body)
    assert "made-up-marker" not in str(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None or caught.value.__suppress_context__
    captured = capsys.readouterr()
    assert "made-up-marker" not in captured.out + captured.err


@pytest.mark.parametrize(
    "broken",
    [
        {"timestamp": "made-up-marker"},
        {"entities": [{"type": "mention", "mentioned": {"id": 7}}]},
        {"entities": [{"text": "made-up-marker, and no type"}]},
        {"from": "made-up-marker"},
    ],
)
def test_a_body_the_sdks_model_refuses_is_a_rejection_and_leaves_no_line(
    broken: dict[str, Any], log: CapturedLog, capsys: pytest.CaptureFixture[str]
) -> None:
    # Before step 2 a rejection is a count and nothing else (FR-066). The SDK reports a body it
    # refuses through `logging`, with what the body held; none of that reaches Vy's log.
    with pytest.raises(NotAnActivityError):
        parse({**group_message(), **broken})
    assert log.lines == []
    captured = capsys.readouterr()
    assert "made-up-marker" not in captured.out + captured.err


def test_the_sdks_own_log_is_as_it_was_once_a_body_has_been_read() -> None:
    import logging

    from microsoft_agents.activity import Activity

    sdk = logging.getLogger(Activity.__module__)
    assert not sdk.disabled
    parse(group_message())
    assert not sdk.disabled
    with pytest.raises(NotAnActivityError):
        parse({**group_message(), "timestamp": "not a time"})
    assert not sdk.disabled


def test_an_activity_with_no_conversation_is_refused_by_the_adapter_too() -> None:
    # `parse` refuses it first; the adapter does not rely on that.
    activity = parse(group_message())
    activity.conversation = None  # pyright: ignore[reportAttributeAccessIssue]  # as the SDK's own model allows
    with pytest.raises(NotAnActivityError):
        to_inbound(activity)


def test_what_an_inbound_shows_of_itself_has_no_text_and_no_directory_object_id() -> None:
    shown = repr(_inbound(group_message("made-up-marker words")))
    assert "made-up-marker" not in shown
    assert ANALYST not in shown
