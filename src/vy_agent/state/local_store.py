"""The store inside the process.

It has the same interface as the shared store. Development may run on it alone, and a pod falls
back to it while the shared store is unavailable, so that the pod still deduplicates by itself
(spec 002, FR-010). It is bounded by count and by a claim's life, and it holds what the shared
store holds: digests, and no content.
"""

import time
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
        # A digest and when its claim ends, oldest first: a dict keeps the order of insertion.
        self._claims: dict[str, float] = {}

    def __len__(self) -> int:
        return len(self._claims)

    def _forget_expired(self, now: float) -> None:
        for digest, ends in list(self._claims.items()):
            if ends > now:
                break  # every later one was claimed later, and ends later
            del self._claims[digest]

    def remember(self, conversation_id: str, activity_id: str) -> bool:
        """Records a claim. Returns whether it was new."""
        now = self._clock()
        self._forget_expired(now)
        digest = claim_digest(conversation_id, activity_id)
        if digest in self._claims:
            return False
        while len(self._claims) >= self._max:
            del self._claims[next(iter(self._claims))]  # the oldest gives way
        self._claims[digest] = now + self._ttl
        return True

    async def claim(self, conversation_id: str, activity_id: str) -> ClaimResult:
        new = self.remember(conversation_id, activity_id)
        return ClaimResult.CLAIMED if new else ClaimResult.ALREADY_CLAIMED
