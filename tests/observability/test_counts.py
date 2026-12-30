"""The counts' registry (R18; contracts/logs-and-counts.md, "Counts")."""

import asyncio
import contextlib

import pytest

from tests.conftest import CapturedLog
from vy_agent.observability.counts import COUNTS, Counts, UnlistedCountError

CHAT = "19:0123456789abcdef0123456789abcdef@thread.v2"


def test_a_count_adds_up_by_its_labels() -> None:
    counts = Counts(strict=True)
    counts.add("dropped", reason="unaddressed", type="message")
    counts.add("dropped", reason="unaddressed", type="message")
    counts.add("dropped", reason="unlisted", type="message")
    counts.add("one_pod_short_seconds", 12.5)
    assert counts.value("dropped", reason="unaddressed", type="message") == 2
    assert counts.value("dropped", reason="unlisted", type="message") == 1
    assert counts.value("dropped", reason="edit", type="messageUpdate") == 0
    assert counts.total("dropped") == 3
    assert counts.value("one_pod_short_seconds") == 12.5


def test_the_snapshot_names_each_count_with_its_labels_in_order() -> None:
    counts = Counts(strict=True)
    counts.add("requests", outcome="handled", command="echo")
    counts.add("duplicates")
    assert counts.snapshot() == {"duplicates": 1, "requests{command=echo,outcome=handled}": 1}


@pytest.mark.parametrize(
    ("name", "labels"),
    [
        ("made_up_count", {}),
        ("dropped", {"conversation": CHAT}),
        ("dropped", {"reason": CHAT}),
        ("requests", {"command": "two words"}),
        ("requests", {"command": ""}),
    ],
)
def test_a_count_or_label_outside_the_list_fails_a_test(name: str, labels: dict[str, str]) -> None:
    with pytest.raises(UnlistedCountError):
        Counts(strict=True).add(name, **labels)


def test_at_run_time_an_unlisted_count_is_not_counted() -> None:
    counts = Counts()
    counts.add("dropped", reason=CHAT)
    counts.add("made_up_count")
    assert counts.snapshot() == {}


def test_no_label_can_be_an_id() -> None:
    counts = Counts()
    for name, labels in COUNTS.items():
        for label in labels:
            counts.add(name, **{label: CHAT})
            counts.add(name, **{label: "29:1abcDEF-user_id-with:colon"})
    assert counts.snapshot() == {}


def test_the_counts_are_written_as_one_line(log: CapturedLog) -> None:
    counts = Counts(strict=True)
    counts.add("rejected", reason="no_token")
    counts.write()
    (line,) = log.events("counts")
    assert line["counts"] == {"rejected{reason=no_token}": 1}


async def test_the_counts_are_written_at_an_interval_and_at_stop(log: CapturedLog) -> None:
    counts = Counts(strict=True)
    counts.add("duplicates")
    task = asyncio.create_task(counts.write_every(0.01))
    await asyncio.sleep(0.035)
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    written = log.events("counts")
    assert len(written) >= 3
    assert written[-1]["counts"] == {"duplicates": 1}
