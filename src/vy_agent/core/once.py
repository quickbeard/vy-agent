"""A line written at most once in a while for each key, from a table of a fixed size.

Some lines Vy must write and must not be made to write without end: the one for a person who is
not one of the investigator's users (spec 002, FR-073), and the one for an addressed message from
an unlisted conversation (FR-016). Each is written at most once an hour for its requester or its
conversation. The table that remembers them holds only so many keys and drops its oldest when it
is full, so a key may be written again sooner, and none is ever left out.
"""

import time
from collections import OrderedDict
from collections.abc import Callable

HOUR_SECONDS = 3600.0


class OncePer:
    """Says whether a key's line is due."""

    def __init__(
        self,
        *,
        seconds: float = HOUR_SECONDS,
        size: int = 1024,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._seconds = seconds
        self._size = max(size, 1)
        self._clock = clock
        # A key and when its line was last written, oldest first.
        self._written: OrderedDict[str, float] = OrderedDict()

    def __len__(self) -> int:
        return len(self._written)

    def due(self, key: str) -> bool:
        """Whether to write the key's line now. Saying yes records that it was written."""
        now = self._clock()
        last = self._written.get(key)
        if last is not None and now - last < self._seconds:
            return False
        if last is None and len(self._written) >= self._size:
            self._written.popitem(last=False)  # the oldest gives way
        self._written[key] = now
        self._written.move_to_end(key)
        return True
