"""The table of requests in flight (FR-026, R3; data-model.md, "In-flight table")."""

import asyncio

import pytest

from vy_agent.core.inflight import InFlight, InFlightEntry


class Clock:
    def __init__(self) -> None:
        self.now = 50.0

    def __call__(self) -> float:
        return self.now


async def _wait_for(event: asyncio.Event) -> str:
    await event.wait()
    return "done"


async def test_a_task_is_in_the_table_with_its_id_and_start_until_it_ends() -> None:
    clock = Clock()
    table = InFlight(clock=clock)
    finish = asyncio.Event()
    task = table.start("1798150291475", _wait_for(finish))
    assert len(table) == 1
    assert table.entries() == (InFlightEntry("1798150291475", 50.0),)
    finish.set()
    assert await task == "done"
    assert len(table) == 0


async def test_tasks_are_listed_oldest_first_and_one_may_have_no_id() -> None:
    clock = Clock()
    table = InFlight(clock=clock)
    finish = asyncio.Event()
    table.start("first", _wait_for(finish))
    clock.now += 1
    table.start(None, _wait_for(finish))
    assert table.entries() == (InFlightEntry("first", 50.0), InFlightEntry(None, 51.0))
    await table.end()


async def test_a_task_that_fails_or_is_cancelled_leaves_the_table_too() -> None:
    async def fail() -> None:
        raise RuntimeError("made up")

    table = InFlight()
    failed = table.start("fails", fail())
    cancelled = table.start("cancelled", _wait_for(asyncio.Event()))
    cancelled.cancel()
    await asyncio.wait([failed, cancelled])
    assert len(table) == 0
    assert isinstance(failed.exception(), RuntimeError)


async def test_waiting_returns_what_did_not_finish_inside_the_budget() -> None:
    table = InFlight()
    finish, never = asyncio.Event(), asyncio.Event()
    table.start("finishes", _wait_for(finish))
    table.start("does not", _wait_for(never))
    asyncio.get_running_loop().call_later(0.01, finish.set)
    unfinished = await table.wait(0.2)
    assert [entry.activity_id for entry in unfinished] == ["does not"]
    # Nothing was cancelled by the wait: what becomes of it is the caller's.
    assert len(table) == 1
    await table.end()
    assert len(table) == 0


async def test_waiting_with_nothing_in_flight_or_no_budget_returns_at_once() -> None:
    table = InFlight()
    assert await table.wait(5) == ()
    table.start("still here", _wait_for(asyncio.Event()))
    async with asyncio.timeout(0.5):
        assert [entry.activity_id for entry in await table.wait(0)] == ["still here"]
    await table.end()
    await table.end()  # with nothing left, it does nothing


async def test_the_table_holds_its_tasks_so_none_is_lost_half_way() -> None:
    import gc

    table = InFlight()
    finish = asyncio.Event()
    table.start("kept", _wait_for(finish))
    gc.collect()
    assert len(table) == 1
    finish.set()
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert len(table) == 0


@pytest.mark.parametrize("budget", [-1.0, 0.0])
async def test_a_budget_that_is_spent_waits_for_nothing(budget: float) -> None:
    table = InFlight()
    table.start("x", _wait_for(asyncio.Event()))
    assert len(await table.wait(budget)) == 1
    await table.end()
