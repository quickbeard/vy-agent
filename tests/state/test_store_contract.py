"""The contract of `StateStore.claim`, run against every store (FR-009, SC-004, R10).

The same tests run against Redis's stand-in, against the store inside the process, and against a
real Redis when `VY_TEST_REDIS_URL` names one, as CI's image job does.
"""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Callable

import fakeredis
import pytest
import redis.asyncio as redis

from vy_agent.core.ports import ClaimResult, StateStore
from vy_agent.state.keys import Keys
from vy_agent.state.local_store import LocalStore
from vy_agent.state.redis_store import RedisStore

CHAT = "19:0123456789abcdef0123456789abcdef@thread.v2"
OTHER_CHAT = "19:fedcba9876543210fedcba9876543210@thread.v2"
MESSAGE = "1798150291475"
REAL = os.environ.get("VY_TEST_REDIS_URL", "")

# How one test makes its stores: each call gives another pod's view of the same store.
Pods = Callable[[float], StateStore]


@pytest.fixture(params=["redis-stand-in", "in-process", "real-redis"])
async def pods(request: pytest.FixtureRequest) -> AsyncIterator[Pods]:
    """A factory of stores that share their records, as pods of one bot do."""
    kind: str = request.param
    clients: list[redis.Redis] = []
    if kind == "in-process":
        shared: dict[float, LocalStore] = {}

        def local(ttl: float) -> StateStore:
            # One process is one pod: every "pod" here is the same table.
            return shared.setdefault(ttl, LocalStore(ttl_seconds=ttl))

        yield local
        return
    if kind == "real-redis" and not REAL:
        pytest.skip("VY_TEST_REDIS_URL names no Redis")
    server = fakeredis.FakeServer()
    # A prefix of its own for each test, so that a real Redis can be shared between runs.
    keys = Keys(f"vytest{uuid.uuid4().hex[:8]}", "11111111-1111-1111-1111-111111111111")

    def pod(ttl: float) -> StateStore:
        if kind == "real-redis":
            client = redis.Redis.from_url(REAL)  # a test's own address, never a deployment's
        else:
            client = fakeredis.FakeAsyncRedis(server=server)
        clients.append(client)
        return RedisStore(client, keys, ttl_seconds=ttl)

    yield pod
    for client in clients:
        await client.aclose()


async def test_the_first_claim_wins_and_the_second_does_not(pods: Pods) -> None:
    store = pods(60)
    assert await store.claim(CHAT, MESSAGE) is ClaimResult.CLAIMED
    assert await store.claim(CHAT, MESSAGE) is ClaimResult.ALREADY_CLAIMED


async def test_another_pod_sees_the_claim(pods: Pods) -> None:
    assert await pods(60).claim(CHAT, MESSAGE) is ClaimResult.CLAIMED
    assert await pods(60).claim(CHAT, MESSAGE) is ClaimResult.ALREADY_CLAIMED


async def test_two_pods_at_the_same_instant_and_exactly_one_claims(pods: Pods) -> None:
    for trial in range(50):
        results = await asyncio.gather(
            pods(60).claim(CHAT, f"{MESSAGE}{trial}"), pods(60).claim(CHAT, f"{MESSAGE}{trial}")
        )
        assert sorted(results) == [ClaimResult.ALREADY_CLAIMED, ClaimResult.CLAIMED]


async def test_one_id_from_two_conversations_is_two_activities(pods: Pods) -> None:
    store = pods(60)
    assert await store.claim(CHAT, MESSAGE) is ClaimResult.CLAIMED
    assert await store.claim(OTHER_CHAT, MESSAGE) is ClaimResult.CLAIMED
    assert await store.claim(CHAT, MESSAGE) is ClaimResult.ALREADY_CLAIMED


async def test_two_ids_in_one_conversation_are_two_activities(pods: Pods) -> None:
    store = pods(60)
    assert await store.claim(CHAT, MESSAGE) is ClaimResult.CLAIMED
    assert await store.claim(CHAT, "1798150291476") is ClaimResult.CLAIMED


async def test_a_claim_expires(pods: Pods) -> None:
    store = pods(0.05)
    assert await store.claim(CHAT, MESSAGE) is ClaimResult.CLAIMED
    await asyncio.sleep(0.12)
    assert await store.claim(CHAT, MESSAGE) is ClaimResult.CLAIMED
