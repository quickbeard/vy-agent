"""Vy's counts: numbers since the pod started, kept in the process and written to the log.

The counts and their labels are those of `specs/002-bot-foundation/contracts/logs-and-counts.md`.
No label is an ID. A label whose values the contract lists takes those and no other. Any other
label has a form an ID does not fit: Teams' IDs carry a colon, a hyphen or an upper-case letter,
or are all digits, and no form here admits those. Such a label also takes only so many different
values in a pod's life, and one more is counted as `other`, so that nothing off the wire can make
the table grow without end. How the counts are exported is spec 006's; until then they are a
`counts` line in the log, at an interval and when the pod stops.
"""

import asyncio
import re
from collections.abc import Mapping

from vy_agent.core.inbound import Admission, Outcome
from vy_agent.observability.logging import emit

# A label's values: those the contract lists, or a form for a label it leaves open.
Values = frozenset[str] | re.Pattern[str]

# An activity's type, as Teams names it: letters.
_TYPE = re.compile(r"[A-Za-z]{1,40}")
# A lower-case word: a command's name, a cause, a region, a kind, an operation.
_WORD = re.compile(r"[a-z][a-z0-9_]{0,39}")
# An exception's type.
_ERROR = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,59}")
# An HTTP status, or a word for a refusal that had none.
_STATUS = re.compile(r"\d{3}|[a-z][a-z_]{0,39}")

OTHER = "other"
# How many different values a label without a list takes before the rest are `other`.
MOST_VALUES = 50


def _listed(*values: str) -> frozenset[str]:
    return frozenset(values)


# Each count, the labels it takes and their values (contracts/logs-and-counts.md, "Counts").
COUNTS: Mapping[str, Mapping[str, Values]] = {
    "activities": {"type": _TYPE, "admission": frozenset(map(str, Admission))},
    "dropped": {
        "reason": _listed(
            *("unaddressed", "unlisted", "other_tenant", "no_id", "not_a_message", "edit"),
            # The investigator's alone: a person who is not one of its users addressed it.
            "not_a_user",
        ),
        "type": _TYPE,
    },
    "requests": {"outcome": frozenset(map(str, Outcome)), "command": _WORD},
    "fixed_lines_not_sent": {"bound": _listed("at_one_time", "for_a_conversation"), "kind": _WORD},
    "duplicates": {},
    "rejected": {
        "reason": _listed(
            *("no_token", "bad_token", "wrong_issuer", "no_reply_address"),
            *("address_mismatch", "too_large", "not_an_activity"),
        )
    },
    "refused_calls": {},
    "store_fallbacks": {"operation": _WORD},
    "updates": {"kind": _listed("as_message", "edit", "would_qualify_store_down")},
    "held": {"result": _listed("released", "over_limit", "past_deadline", "lost")},
    "discarded_at_close": {},
    "connections_lost": {"cause": _WORD, "region": _WORD, "in_stop": _listed("yes", "no")},
    "connections_refused": {
        "region": _WORD,
        "kind": _listed("first", "renewal", "takeover"),
        "status": _STATUS,
    },
    "renewals_refused_while_giving": {},
    "renewal_waits_expired": {},
    "stops": {"result": _listed("taken_over", "no_taker", "failed", "forced")},
    "one_pod_short_seconds": {},
    "standby_connected_alone": {
        "reason": _listed(
            "lost_pod", "untaken_stop", "failed_takeover", "wait_ended", "store_unavailable"
        )
    },
    "handler_failures": {"error": _ERROR},
}


class UnlistedCountError(Exception):
    """A count, a label or a label's value that the contract does not list."""


def _key(name: str, labels: Mapping[str, str]) -> str:
    if not labels:
        return name
    inside = ",".join(f"{label}={labels[label]}" for label in sorted(labels))
    return f"{name}{{{inside}}}"


class Counts:
    """The registry of counts for one pod."""

    def __init__(self, *, strict: bool = False) -> None:
        self._strict = strict
        self._numbers: dict[str, float] = {}
        # The different values each open label has taken, by count and label.
        self._seen: dict[tuple[str, str], set[str]] = {}

    def _open_value(self, name: str, label: str, form: re.Pattern[str], value: object) -> str:
        """A value for a label without a list: itself, or `other` when it has not the label's
        form or the label has taken its share of values."""
        if not isinstance(value, str) or form.fullmatch(value) is None:
            if self._strict:
                raise UnlistedCountError(name)
            return OTHER
        seen = self._seen.setdefault((name, label), set())
        if value not in seen and len(seen) >= MOST_VALUES:
            return OTHER
        seen.add(value)
        return value

    def add(self, name: str, amount: float = 1, /, **labels: str) -> None:
        """Adds to a count. A count, a label or a listed label's value that the contract does
        not have is refused: an error under test, and nothing counted when Vy runs. A value
        without its form, for a label the contract leaves open, is an error under test and is
        counted as `other` when Vy runs, since such a value can come off the wire."""
        listed = COUNTS.get(name)
        if listed is None or not set(labels) <= set(listed):
            if self._strict:
                raise UnlistedCountError(name)
            return
        checked: dict[str, str] = {}
        for label, value in labels.items():
            values = listed[label]
            if isinstance(values, re.Pattern):
                checked[label] = self._open_value(name, label, values, value)
            elif value in values:
                checked[label] = value
            elif self._strict:
                raise UnlistedCountError(name)
            else:
                return
        key = _key(name, checked)
        self._numbers[key] = self._numbers.get(key, 0) + amount

    def value(self, name: str, **labels: str) -> float:
        """One count with exactly these labels; zero if it was never added to."""
        return self._numbers.get(_key(name, labels), 0)

    def total(self, name: str) -> float:
        """One count over all its labels."""
        return sum(
            number
            for key, number in self._numbers.items()
            if key == name or key.startswith(name + "{")
        )

    def snapshot(self) -> dict[str, float]:
        """Every count that is not zero, by its name and labels."""
        return dict(sorted(self._numbers.items()))

    def write(self) -> None:
        """Writes the counts as one `counts` line."""
        emit("counts", counts=self.snapshot())

    async def write_every(self, seconds: float) -> None:
        """Writes the counts at an interval until cancelled, and once more on the way out."""
        try:
            while True:
                await asyncio.sleep(seconds)
                self.write()
        finally:
            self.write()
