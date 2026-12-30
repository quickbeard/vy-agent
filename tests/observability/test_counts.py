"""The counts' registry (R18; contracts/logs-and-counts.md, "Counts")."""

import asyncio
import contextlib

import pytest

from tests.conftest import CapturedLog
from vy_agent.core.inbound import Admission, Outcome
from vy_agent.observability.counts import COUNTS, MOST_VALUES, Counts, UnlistedCountError

CHAT = "19:0123456789abcdef0123456789abcdef@thread.v2"
# The forms Teams' IDs take: a conversation's, a person's in Teams and in the directory, a
# tenant's, and a message's.
IDS = [
    CHAT,
    "29:1abcDEF-user_id-with:colon",
    "0f8fad5b-d9cb-469f-a165-70867728950e",
    "0F8FAD5B-D9CB-469F-A165-70867728950E",
    "1798150291475",
]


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
        ("requests", {"outcome": "made_up_outcome"}),
        ("rejected", {"reason": "made_up_reason"}),
        ("stops", {"result": "0f8fad5b-d9cb-469f-a165-70867728950e"}),
        ("connections_refused", {"status": "1798150291475"}),
        ("handler_failures", {"error": "ValueError: text"}),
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


@pytest.mark.parametrize("an_id", IDS)
def test_no_label_can_be_an_id(an_id: str) -> None:
    for name, labels in COUNTS.items():
        for label in labels:
            with pytest.raises(UnlistedCountError):
                Counts(strict=True).add(name, **{label: an_id})
    counts = Counts()
    for name, labels in COUNTS.items():
        for label in labels:
            counts.add(name, **{label: an_id})
    written = counts.snapshot()
    assert not any(an_id in key for key in written)
    # What was counted at all was counted as `other`, for the labels the contract leaves open.
    assert all(key.endswith("=other}") for key in written)


def test_a_listed_labels_values_are_the_contracts() -> None:
    counts = Counts(strict=True)
    for admission in Admission:
        counts.add("activities", type="message", admission=admission)
    for outcome in Outcome:
        counts.add("requests", outcome=outcome, command="echo")
    assert counts.total("activities") == len(Admission)
    assert counts.total("requests") == len(Outcome)


def test_a_value_off_the_wire_without_its_form_is_counted_as_other() -> None:
    counts = Counts()
    counts.add("activities", type="message", admission="admitted")
    counts.add("activities", type="not a type: " + CHAT, admission="admitted")
    assert counts.snapshot() == {
        "activities{admission=admitted,type=message}": 1,
        "activities{admission=admitted,type=other}": 1,
    }


def test_an_open_label_takes_only_so_many_values() -> None:
    counts = Counts(strict=True)
    names = [
        "".join(chr(ord("a") + int(digit)) for digit in f"{number:03}") for number in range(60)
    ]
    for name in names:
        counts.add("activities", type=name, admission="admitted")
    counts.add("activities", type=names[0], admission="admitted")
    written = counts.snapshot()
    assert len(written) == MOST_VALUES + 1
    assert written["activities{admission=admitted,type=other}"] == 60 - MOST_VALUES
    assert written[f"activities{{admission=admitted,type={names[0]}}}"] == 2
    assert counts.total("activities") == 61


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
