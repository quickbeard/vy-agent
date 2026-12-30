"""The store a pod uses: the shared one, and the pod's own while the shared one is unavailable.

When the shared store can't be reached, each pod deduplicates by itself and goes on handling, and
says so in its log, its counts and its health (spec 002, FR-010). A claim the shared store granted
is remembered in the pod too, so that a second copy that arrives during an outage is still caught
by the pod that handled the first. And a claim the shared store grants is refused when the pod
remembers the message: it handled it while the store was away, and the store never heard.
"""

from vy_agent.core.ports import ClaimResult, Counts, Events, StateStore
from vy_agent.state.local_store import LocalStore

OK = "ok"
UNAVAILABLE = "unavailable"
LOCAL = "local"


class FallbackStore:
    """`StateStore` over a shared store and a local one. With no shared store it is local alone."""

    def __init__(
        self, shared: StateStore | None, local: LocalStore, *, counts: Counts, events: Events
    ) -> None:
        self._shared = shared
        self._local = local
        self._counts = counts
        self._events = events
        self._state = LOCAL if shared is None else OK

    @property
    def state(self) -> str:
        """`ok`, `unavailable`, or `local` for a pod with no shared store, for the pod's health."""
        return self._state

    @property
    def available(self) -> bool:
        """Whether the shared store answered its last call. A pod with none is its own store."""
        return self._state != UNAVAILABLE

    def _became(self, state: str) -> None:
        if state != self._state:
            self._state = state
            self._events.emit("store", state=state)

    async def claim(self, conversation_id: str, activity_id: str) -> ClaimResult:
        if self._shared is None:
            return await self._local.claim(conversation_id, activity_id)
        result = await self._shared.claim(conversation_id, activity_id)
        if result is ClaimResult.UNAVAILABLE:
            self._became(UNAVAILABLE)
            self._counts.add("store_fallbacks", operation="claim")
            return await self._local.claim(conversation_id, activity_id)
        self._became(OK)
        if result is ClaimResult.CLAIMED and not self._local.remember(conversation_id, activity_id):
            return ClaimResult.ALREADY_CLAIMED  # this pod handled it while the store was away
        return result
