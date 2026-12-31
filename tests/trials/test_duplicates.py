"""SC-004: an activity delivered twice, to one pod or to two at the same instant, is answered
once in every one of 1,000 trials. Two activities with the same ID from two conversations are
each answered."""

import asyncio
from collections import Counter

import fakeredis
import pytest

from tests.standins.pod import made_up_settings, running_pod
from tests.standins.reply_service import ReplyService, serve_replies
from tests.teams.made_up import ANOTHER_CHAT, GROUP_CHAT, group_message
from vy_agent.state.keys import Keys
from vy_agent.state.redis_store import RedisStore

pytestmark = pytest.mark.trials

TRIALS = 1000


def _message(number: int, chat: str = GROUP_CHAT) -> dict[str, object]:
    return group_message(f"echo {number}", message_id=str(1798150000000 + number), chat=chat)


def _answers(service: ReplyService) -> Counter[tuple[object, object]]:
    """How many replies each activity got, by its conversation and its ID."""
    return Counter(
        (reply["conversation"]["id"], reply["replyToId"]) for reply in service.activities
    )


async def test_delivered_twice_to_one_pod_each_is_answered_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with serve_replies() as service:
        async with running_pod(made_up_settings(monkeypatch), service) as pod:
            for start in range(0, TRIALS, 25):
                numbers = range(start, start + 25)
                # Both copies of each at the same instant, and every activity of the batch.
                await asyncio.gather(
                    *(pod.post(_message(number)) for number in numbers for _ in range(2))
                )
                await pod.settled()
            assert pod.app.counts.value("duplicates") == TRIALS
        answers = _answers(service)
    assert len(answers) == TRIALS
    assert set(answers.values()) == {1}


async def test_delivered_to_two_pods_at_the_same_instant_each_is_answered_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = fakeredis.FakeServer()
    keys = Keys("vy", "")
    stores = [
        RedisStore(fakeredis.FakeAsyncRedis(server=server), keys, ttl_seconds=600) for _ in range(2)
    ]
    first_settings = made_up_settings(monkeypatch)
    second_settings = made_up_settings(monkeypatch)
    async with serve_replies() as service:
        async with (
            running_pod(first_settings, service, shared=stores[0]) as first,
            running_pod(second_settings, service, shared=stores[1]) as second,
        ):
            for start in range(0, TRIALS, 25):
                numbers = range(start, start + 25)
                await asyncio.gather(
                    *(pod.post(_message(number)) for number in numbers for pod in (first, second))
                )
                await first.settled()
                await second.settled()
            duplicates = first.app.counts.value("duplicates") + second.app.counts.value(
                "duplicates"
            )
            assert duplicates == TRIALS
            # Neither pod fell back to its own table: the shared store settled each one.
            assert first.app.counts.total("store_fallbacks") == 0
            assert second.app.counts.total("store_fallbacks") == 0
        answers = _answers(service)
    assert len(answers) == TRIALS
    assert set(answers.values()) == {1}


async def test_one_id_from_two_conversations_is_answered_in_both(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with serve_replies() as service:
        async with running_pod(made_up_settings(monkeypatch), service) as pod:
            for start in range(0, TRIALS, 25):
                numbers = range(start, start + 25)
                await asyncio.gather(
                    *(
                        pod.post(_message(number, chat))
                        for number in numbers
                        for chat in (GROUP_CHAT, ANOTHER_CHAT)
                    )
                )
                await pod.settled()
            assert pod.app.counts.value("duplicates") == 0
        answers = _answers(service)
    assert len(answers) == 2 * TRIALS
    assert set(answers.values()) == {1}
