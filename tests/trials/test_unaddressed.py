"""SC-002: of 1,000 made-up messages that don't mention Vy, none produces a reply or a shared
record. As production none produces a log line; otherwise the only line for each is its arrival,
by ID and type."""

import asyncio

import pytest

from tests.conftest import CapturedLog
from tests.standins.pod import BOT, NoSignIn, RunningPod, made_up_settings, running_pod
from tests.standins.reply_service import serve_replies
from tests.teams.made_up import ANOTHER_BOT, SOMEONE_ELSE, group_message, mention_of, quoted_reply

pytestmark = pytest.mark.trials

TRIALS = 1000
MARKER = "made-up-marker"
OF_THE_POD = {"starting", "started", "stopping", "counts", "stopped"}


def _unaddressed(number: int) -> dict[str, object]:
    """One of several kinds of message that are not for Vy, each with an ID of its own."""
    message_id = str(1798150000000 + number)
    kinds = [
        f"{MARKER} lunch at noon? ({number})",
        f"@Vy echo {MARKER} {number}",  # reads like a mention
        f"<at>Vy</at> echo {MARKER} {number}",  # reads like one as Teams writes it
        f"echo {MARKER} {number}",  # a command's word, and no mention
    ]
    body = group_message(kinds[number % len(kinds)], mention=False, message_id=message_id)
    if number % 5 == 0:
        # Mentions of other people and of another bot, and a quote: none of them Vy's.
        body["entities"] += [
            mention_of(SOMEONE_ELSE, "Someone Else"),
            mention_of(ANOTHER_BOT, "Another Bot"),
            quoted_reply("1798150200000"),
        ]
    return body


async def _send_all(pod: RunningPod) -> None:
    for start in range(0, TRIALS, 50):
        answers = await asyncio.gather(
            *(pod.post(_unaddressed(number)) for number in range(start, start + 50))
        )
        assert {answer.status_code for answer in answers} == {202}
    await pod.settled()


async def test_outside_production_each_leaves_its_arrival_line_and_nothing_else(
    monkeypatch: pytest.MonkeyPatch, log: CapturedLog
) -> None:
    settings = made_up_settings(monkeypatch)
    async with serve_replies() as service, running_pod(settings, service) as pod:
        await _send_all(pod)
        assert service.activities == []
        assert len(pod.app.local) == 0
        assert pod.app.counts.snapshot() == {
            "activities{admission=admitted,type=message}": TRIALS,
            "dropped{reason=unaddressed,type=message}": TRIALS,
        }
    lines = [line for line in log.lines if line["event"] not in OF_THE_POD]
    assert len(lines) == TRIALS
    assert {line["event"] for line in lines} == {"arrived"}
    assert {line["type"] for line in lines} == {"message"}
    assert {line["activity"] for line in lines} == {
        str(1798150000000 + number) for number in range(TRIALS)
    }
    assert all(
        set(line) == {"at", "level", "event", "pod", "activity", "type", "conversation"}
        for line in lines
    )
    assert MARKER not in log.text


async def test_as_production_none_leaves_a_line(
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
    # order of checks does as production. Its shared store is never asked: nothing is claimed.
    async with running_pod(settings, sign_in=NoSignIn()) as pod:
        await _send_all(pod)
        assert len(pod.app.local) == 0
        assert pod.app.store.state == "ok"  # never called, so never found unavailable
        assert pod.app.counts.snapshot() == {
            "activities{admission=admitted,type=message}": TRIALS,
            "dropped{reason=unaddressed,type=message}": TRIALS,
        }
    assert {line["event"] for line in log.lines} == OF_THE_POD
    assert MARKER not in log.text
    assert "1798150" not in log.text
