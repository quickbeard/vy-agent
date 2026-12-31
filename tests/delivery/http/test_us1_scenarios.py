"""User Story 1, scenarios 1 to 7, through the messaging endpoint in the local mode (spec.md):
a message addressed to Vy is answered, and no other message leaves a trace.

Scenario 8, the same on the socket path, is phase 6's.
"""

from collections.abc import AsyncIterator

import fakeredis
import pytest

from tests.conftest import CapturedLog
from tests.standins.pod import BOT, NoSignIn, RunningPod, made_up_settings, running_pod
from tests.standins.reply_service import serve_replies
from tests.teams.made_up import (
    ANALYST,
    ANOTHER_CHAT,
    GROUP_CHAT,
    MESSAGE_ID,
    PERSON,
    group_message,
    one_on_one_message,
    quoted_message,
)
from vy_agent.state.keys import Keys
from vy_agent.state.redis_store import RedisStore


def _since_the_start(log: CapturedLog) -> list[dict[str, object]]:
    """The lines written for activities: every line but the pod's own two of its start."""
    return [line for line in log.lines if line["event"] not in ("starting", "started")]


@pytest.fixture
async def pod(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[RunningPod]:
    async with (
        serve_replies() as service,
        running_pod(made_up_settings(monkeypatch), service) as pod,
    ):
        yield pod


async def test_1_a_mention_with_echo_is_answered_in_that_chat_as_plain_text(
    pod: RunningPod, log: CapturedLog
) -> None:
    assert await pod.send(group_message("echo hello")) == 202
    assert pod.service is not None
    (reply,) = pod.service.activities
    assert (reply["text"], reply["textFormat"]) == ("hello", "plain")
    assert reply["conversation"]["id"] == GROUP_CHAT
    assert [line["outcome"] for line in log.events("request")] == ["handled"]


async def test_2_a_message_that_does_not_mention_vy_gets_nothing_and_leaves_no_record(
    pod: RunningPod, log: CapturedLog
) -> None:
    assert await pod.send(group_message("made-up-marker about lunch", mention=False)) == 202
    assert pod.replies == []
    assert len(pod.app.local) == 0
    assert pod.app.counts.value("dropped", reason="unaddressed", type="message") == 1
    # A bot that is not production also notes its ID and type as it arrives, and nothing else.
    (line,) = _since_the_start(log)
    assert (line["event"], line["activity"], line["type"], line["conversation"]) == (
        "arrived",
        MESSAGE_ID,
        "message",
        GROUP_CHAT,
    )
    assert "made-up-marker" not in log.text
    assert PERSON not in log.text
    assert ANALYST not in log.text


async def test_2_as_production_its_only_trace_is_a_count(
    monkeypatch: pytest.MonkeyPatch, log: CapturedLog, tmp_path: object
) -> None:
    settings = made_up_settings(
        monkeypatch,
        **BOT,
        VY_ENVIRONMENT="production",
        VY_STATE_URL="rediss://vy:made-up-password@store.example.test:6380/0",
        VY_DECLINE_FILE=str(tmp_path),
    )
    # A pod with credentials is not served before phase 4. Composed here, it shows what the
    # order of checks does as production with a message that is not for Vy.
    async with running_pod(settings, sign_in=NoSignIn()) as production:
        assert await production.send(group_message("made-up-marker", mention=False)) == 202
        assert production.app.counts.snapshot() == {
            "activities{admission=admitted,type=message}": 1,
            "dropped{reason=unaddressed,type=message}": 1,
        }
        assert len(production.app.local) == 0
    assert [line["event"] for line in log.lines] == [
        "starting",
        "started",
        "stopping",
        "counts",
        "stopped",
    ]
    assert MESSAGE_ID not in log.text
    assert "made-up" not in log.text


@pytest.mark.parametrize("text", ["@Vy echo hello", "<at>Vy</at> echo hello"])
async def test_3_text_that_reads_like_a_mention_and_carries_none_is_treated_the_same(
    text: str, pod: RunningPod, log: CapturedLog
) -> None:
    assert await pod.send(group_message(text, mention=False)) == 202
    assert pod.replies == []
    assert len(pod.app.local) == 0
    assert pod.app.counts.value("dropped", reason="unaddressed", type="message") == 1
    assert [line["event"] for line in _since_the_start(log)] == ["arrived"]


async def test_4_in_the_one_on_one_chat_no_mention_is_needed(pod: RunningPod) -> None:
    assert await pod.send(one_on_one_message("echo hello")) == 202
    assert pod.replies == ["hello"]


async def test_5_an_activity_delivered_twice_to_one_pod_is_answered_once(
    pod: RunningPod, log: CapturedLog
) -> None:
    assert await pod.send(group_message("echo hello")) == 202
    assert await pod.send(group_message("echo hello")) == 202
    assert pod.replies == ["hello"]
    assert pod.app.counts.value("duplicates") == 1
    assert [line["outcome"] for line in log.events("request")] == ["handled", "duplicate"]


async def test_5_an_activity_delivered_to_two_pods_is_answered_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = fakeredis.FakeServer()
    keys = Keys("vy", "")
    async with serve_replies() as service:
        first_settings = made_up_settings(monkeypatch)
        second_settings = made_up_settings(monkeypatch)
        stores = [
            RedisStore(fakeredis.FakeAsyncRedis(server=server), keys, ttl_seconds=600)
            for _ in range(2)
        ]
        async with (
            running_pod(first_settings, service, shared=stores[0]) as first,
            running_pod(second_settings, service, shared=stores[1]) as second,
        ):
            assert await first.send(group_message("echo hello")) == 202
            assert await second.send(group_message("echo hello")) == 202
            assert first.replies == ["hello"]
            assert first.app.counts.value("duplicates") == 0
            assert second.app.counts.value("duplicates") == 1
            # The same ID from another conversation is another activity, on either pod.
            assert await second.send(group_message("echo again", chat=ANOTHER_CHAT)) == 202
            assert first.replies == ["hello", "again"]


async def test_6_a_reply_that_quotes_a_message_is_recognized_and_none_of_the_quote_comes_back(
    pod: RunningPod, log: CapturedLog
) -> None:
    assert await pod.send(quoted_message("echo hello")) == 202
    assert pod.replies == ["hello"]
    assert "quoted words" not in log.text


async def test_7_a_message_that_names_no_command_gets_the_line_that_lists_them(
    pod: RunningPod, log: CapturedLog
) -> None:
    assert await pod.send(group_message("made-up-marker please")) == 202
    assert pod.replies == ["I don't know that command. I can do: echo."]
    assert [line["outcome"] for line in log.events("request")] == ["no_command"]
    assert "made-up-marker" not in log.text


@pytest.mark.parametrize("text", ["", "hello echo this"])
async def test_7_a_mention_alone_or_not_first_names_no_command(text: str, pod: RunningPod) -> None:
    body = group_message(text)
    if text:
        body["text"] = "hello <at>Vy</at> echo this"
    assert await pod.send(body) == 202
    assert pod.replies == ["I don't know that command. I can do: echo."]
