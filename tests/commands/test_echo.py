"""`echo`, the first of the two diagnostic commands (FR-060, R20; contracts/commands.md)."""

from vy_agent.commands.echo import ECHO_LIMIT, NOTHING_TO_ECHO, echo, register
from vy_agent.core.commands import Registry
from vy_agent.core.inbound import ConversationKind, Request


class Replies:
    def __init__(self) -> None:
        self.sent: list[str] = []

    async def send(self, text: str) -> None:
        self.sent.append(text)


def _request(text: str) -> Request:
    return Request(
        activity_id="1798150291475",
        requester_id="29:1abcDEF-made-up-user_id-with:colon",
        conversation_id="19:0123456789abcdef0123456789abcdef@thread.v2",
        conversation_kind=ConversationKind.GROUP_CHAT,
        text=text,
    )


async def test_echo_replies_with_the_text_that_follows_it() -> None:
    replies = Replies()
    await echo(_request("hello,  **world** <at>Someone</at>"), replies)
    assert replies.sent == ["hello,  **world** <at>Someone</at>"]


async def test_echo_cuts_its_reply_at_the_limit() -> None:
    replies = Replies()
    await echo(_request("a" * (ECHO_LIMIT + 500)), replies)
    assert replies.sent == ["a" * ECHO_LIMIT]
    assert ECHO_LIMIT == 1000


async def test_echo_with_nothing_after_it_says_so_in_a_fixed_line() -> None:
    # An empty message can't be posted, and a failure would read as a fault of Vy's.
    replies = Replies()
    await echo(_request(""), replies)
    assert replies.sent == [NOTHING_TO_ECHO]


def test_echo_is_added_through_the_registration_a_later_feature_uses() -> None:
    registry = Registry()
    register(registry)
    assert registry.names == ("echo",)
    route = registry.route("ECHO hello")
    assert route is not None
    assert route.handler is echo
