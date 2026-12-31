"""What the two agents add to the core's types (FR-073; data-model.md `Inbound.sender_object_id`,
`Request.requester_object_id`, `Outcome`)."""

from vy_agent.core.inbound import ConversationKind, Inbound, Kind, Outcome, Request, SenderKind
from vy_agent.observability.counts import COUNTS, Counts

ANALYST = "aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa"


def _inbound(**more: object) -> Inbound:
    return Inbound(
        kind=Kind.MESSAGE,
        type="message",
        conversation_id="19:0123456789abcdef0123456789abcdef@thread.v2",
        conversation_kind=ConversationKind.GROUP_CHAT,
        sender_kind=SenderKind.PERSON,
        **more,  # pyright: ignore[reportArgumentType]  # the fields under test, by name
    )


def test_an_activity_carries_its_senders_directory_object_id_or_none() -> None:
    assert _inbound().sender_object_id is None
    assert _inbound(sender_object_id=ANALYST).sender_object_id == ANALYST


def test_a_request_carries_the_requesters_directory_object_id_or_none() -> None:
    request = Request(
        activity_id="1798150291475",
        requester_id="29:1abcDEF-user_id-with:colon",
        conversation_id="19:0123456789abcdef0123456789abcdef@thread.v2",
        conversation_kind=ConversationKind.GROUP_CHAT,
        text="hello",
    )
    assert request.requester_object_id is None
    with_id = Request(
        activity_id=request.activity_id,
        requester_id=request.requester_id,
        conversation_id=request.conversation_id,
        conversation_kind=request.conversation_kind,
        text=request.text,
        requester_object_id=ANALYST,
    )
    assert with_id.requester_object_id == ANALYST


def test_a_directory_object_id_is_not_in_what_either_type_shows_of_itself() -> None:
    # A message's text is kept out of `repr` already. A later handler that puts a request into
    # an error's message must not carry the ID there either.
    inbound = _inbound(sender_object_id=ANALYST)
    request = Request(
        activity_id="1798150291475",
        requester_id="29:1abcDEF-user_id-with:colon",
        conversation_id=inbound.conversation_id,
        conversation_kind=inbound.conversation_kind,
        text="hello",
        requester_object_id=ANALYST,
    )
    assert ANALYST not in repr(inbound)
    assert ANALYST not in repr(request)
    assert ANALYST not in f"{request}"


def test_a_refused_sender_is_an_outcome_of_its_own_between_unaddressed_and_the_claim() -> None:
    order = list(Outcome)
    assert Outcome.NOT_A_USER == "not_a_user"
    assert order.index(Outcome.UNADDRESSED) < order.index(Outcome.NOT_A_USER)
    assert order.index(Outcome.NOT_A_USER) < order.index(Outcome.NO_ID)


def test_a_refused_sender_is_counted_as_dropped_with_a_reason_of_its_own() -> None:
    counts = Counts(strict=True)
    counts.add("dropped", reason="not_a_user", type="message")
    assert counts.value("dropped", reason="not_a_user", type="message") == 1
    reasons = COUNTS["dropped"]["reason"]
    assert isinstance(reasons, frozenset)
    assert "not_a_user" in reasons


def test_no_label_of_the_count_can_be_a_persons_directory_object_id() -> None:
    counts = Counts()
    counts.add("dropped", reason=ANALYST, type="message")
    counts.add("dropped", reason="not_a_user", type=ANALYST)
    assert not any(ANALYST in key for key in counts.snapshot())
