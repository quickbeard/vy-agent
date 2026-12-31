"""The requests a pod is handling now (spec 002, FR-026; research.md R3; data-model.md,
"In-flight table").

A delivery path acknowledges an activity and then starts `handle` for it as a task this table
tracks, with the activity's ID and its start time. The table is what a stopping pod waits for,
and what it logs by ID when it could not finish.
"""

import asyncio
import time
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class InFlightEntry:
    """One task that is handling an activity."""

    activity_id: str | None
    started: float


class InFlight:
    """The tasks that are handling an activity, each with its ID and its start time."""

    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        # The table holds each task, so that none is lost to the garbage collector half way.
        self._tasks: dict[asyncio.Task[Any], InFlightEntry] = {}

    def __len__(self) -> int:
        return len(self._tasks)

    def start(self, activity_id: str | None, work: Coroutine[Any, Any, Any]) -> asyncio.Task[Any]:
        """Starts `work` as a tracked task. It leaves the table when it ends, however it ends."""
        task = asyncio.get_running_loop().create_task(work)
        self._tasks[task] = InFlightEntry(activity_id, self._clock())
        task.add_done_callback(self._ended)
        return task

    def _ended(self, task: asyncio.Task[Any]) -> None:
        # `handle` never raises. Were a task to end in an exception all the same, asyncio
        # reports it through `logging`, where Vy keeps its type and place and not its message.
        self._tasks.pop(task, None)

    def entries(self) -> tuple[InFlightEntry, ...]:
        """What is in flight now, oldest first."""
        return tuple(self._tasks.values())

    async def wait(self, budget: float) -> tuple[InFlightEntry, ...]:
        """Waits up to `budget` seconds for what is in flight, and returns what did not finish.
        Nothing is cancelled here: what becomes of the unfinished is the caller's."""
        if self._tasks and budget > 0:
            await asyncio.wait(list(self._tasks), timeout=budget)
        return self.entries()

    async def end(self) -> None:
        """Ends what is still in flight, for a pod that is about to exit, and waits until each
        task has gone."""
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks)
