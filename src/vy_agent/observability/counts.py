"""Vy's counts: numbers since the pod started, kept in the process and written to the log.

The counts and their labels are those of `specs/002-bot-foundation/contracts/logs-and-counts.md`.
No label is an ID: a label's value is a short word such as a reason, a type or a region, and a
value of any other form is refused, so that a conversation's or a person's ID can't become one.
How the counts are exported is spec 006's; until then they are a `counts` line in the log, at an
interval and when the pod stops.
"""

import asyncio
import re
from collections.abc import Mapping

from vy_agent.observability.logging import emit

# Each count and the labels it takes (contracts/logs-and-counts.md, "Counts").
COUNTS: Mapping[str, frozenset[str]] = {
    "activities": frozenset({"type", "admission"}),
    "dropped": frozenset({"reason", "type"}),
    "requests": frozenset({"outcome", "command"}),
    "fixed_lines_not_sent": frozenset({"bound", "kind"}),
    "duplicates": frozenset(),
    "rejected": frozenset({"reason"}),
    "refused_calls": frozenset(),
    "store_fallbacks": frozenset({"operation"}),
    "updates": frozenset({"kind"}),
    "held": frozenset({"result"}),
    "discarded_at_close": frozenset(),
    "connections_lost": frozenset({"cause", "region", "in_stop"}),
    "connections_refused": frozenset({"region", "kind", "status"}),
    "renewals_refused_while_giving": frozenset(),
    "renewal_waits_expired": frozenset(),
    "stops": frozenset({"result"}),
    "one_pod_short_seconds": frozenset(),
    "standby_connected_alone": frozenset({"reason"}),
    "handler_failures": frozenset({"error"}),
}

# A label's value: a type's or a reason's name. An ID has characters this leaves out.
_VALUE = re.compile(r"[A-Za-z0-9_.-]{1,60}")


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

    def add(self, name: str, amount: float = 1, /, **labels: str) -> None:
        """Adds to a count. One the contract does not list is refused: an error under test,
        and nothing counted when Vy runs."""
        allowed = COUNTS.get(name)
        valid = (
            allowed is not None
            and set(labels) <= allowed
            and all(isinstance(value, str) and _VALUE.fullmatch(value) for value in labels.values())
        )
        if not valid:
            if self._strict:
                raise UnlistedCountError(name)
            return
        key = _key(name, labels)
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
