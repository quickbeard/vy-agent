"""The store inside the process.

It has the same interface as the shared store. Development may run on it alone, and a pod falls
back to it while the shared store is unavailable, so that the pod still deduplicates by itself
(spec 002, FR-010). It is bounded by count and by a claim's life, and it holds what the shared
store holds: digests, and no content.
"""

import time
from collections import OrderedDict
from collections.abc import Callable

from vy_agent.core.ports import ClaimResult
from vy_agent.state.keys import claim_digest


class LocalStore:
    """Claims kept in one pod's memory."""

    def __init__(
        self,
        *,
        ttl_seconds: float,
        max_claims: int = 100_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl = ttl_seconds
        self._max = max_claims
        self._clock = clock
        # A digest and when its claim ends, oldest first. An ordered dict gives up its first item
        # in one step however many went before it; a plain dict searches past each one deleted.
        self._claims: OrderedDict[str, float] = OrderedDict()

    def __len__(self) -> int:
        return len(self._claims)

    def _forget_expired(self, now: float) -> None:
        while self._claims:
            oldest = next(iter(self._claims))
            if self._claims[oldest] > now:
                break  # every later one was claimed later, and ends later
            del self._claims[oldest]

    def remember(self, conversation_id: str, activity_id: str) -> bool:
        """Records a claim. Returns whether it was new."""
        now = self._clock()
        self._forget_expired(now)
        digest = claim_digest(conversation_id, activity_id)
        if digest in self._claims:
            return False
        while len(self._claims) >= self._max:
            self._claims.popitem(last=False)  # the oldest gives way
        self._claims[digest] = now + self._ttl
        return True

    async def claim(self, conversation_id: str, activity_id: str) -> ClaimResult:
        new = self.remember(conversation_id, activity_id)
        return ClaimResult.CLAIMED if new else ClaimResult.ALREADY_CLAIMED
