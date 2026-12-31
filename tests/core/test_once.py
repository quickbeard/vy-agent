"""A line written at most once in a while for each key, from a table of a fixed size (FR-016,
FR-073, R18)."""

from vy_agent.core.once import HOUR_SECONDS, OncePer


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_a_keys_line_is_due_once_and_again_after_the_time() -> None:
    clock = Clock()
    once = OncePer(clock=clock)
    assert once.due("a")
    assert not once.due("a")
    clock.now += HOUR_SECONDS - 1
    assert not once.due("a")
    clock.now += 1
    assert once.due("a")
    assert not once.due("a")


def test_each_key_has_its_own_time() -> None:
    clock = Clock()
    once = OncePer(seconds=10, clock=clock)
    assert once.due("a")
    clock.now += 6
    assert once.due("b")
    clock.now += 6
    assert once.due("a")
    assert not once.due("b")


def test_a_full_table_drops_its_oldest_so_no_key_is_left_out() -> None:
    clock = Clock()
    once = OncePer(size=2, clock=clock)
    assert once.due("a")
    assert once.due("b")
    assert once.due("c")  # pushes "a" out
    assert len(once) == 2
    assert not once.due("b")
    assert not once.due("c")
    assert once.due("a")  # sooner than the hour: never left out
    assert len(once) == 2


def test_the_oldest_is_the_one_written_longest_ago() -> None:
    clock = Clock()
    once = OncePer(seconds=10, size=2, clock=clock)
    assert once.due("a")
    clock.now += 1
    assert once.due("b")
    clock.now += 10
    assert once.due("a")  # written again, so "b" is now the oldest
    assert once.due("c")
    assert not once.due("a")
    assert len(once) == 2


def test_a_table_of_no_size_still_holds_one_key() -> None:
    once = OncePer(size=0, clock=Clock())
    assert once.due("a")
    assert not once.due("a")
    assert once.due("b")
