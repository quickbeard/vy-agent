"""What each store does beyond the shared contract: keys, bounds, the fallback, the connection."""

import asyncio
from pathlib import Path

import certifi
import fakeredis
import pytest
import redis.asyncio as redis
from redis.asyncio.retry import Retry
from redis.exceptions import ConnectionError as RedisConnectionError

from tests.conftest import CapturedLog
from tests.standins.lossy_store import serve_lossy_store
from vy_agent.core.ports import ClaimResult
from vy_agent.observability.counts import Counts
from vy_agent.observability.logging import Events
from vy_agent.settings import Settings
from vy_agent.state.fallback import FallbackStore
from vy_agent.state.keys import Keys, bot_digest, claim_digest
from vy_agent.state.local_store import LocalStore
from vy_agent.state.redis_store import RedisStore, connect

CLIENT_ID = "11111111-1111-1111-1111-111111111111"
CHAT = "19:0123456789abcdef0123456789abcdef@thread.v2"
MESSAGE = "1798150291475"


# --- keys


def test_a_bots_digest_is_sixteen_hexadecimal_characters_or_local() -> None:
    digest = bot_digest(CLIENT_ID)
    assert len(digest) == 16
    assert set(digest) <= set("0123456789abcdef")
    assert bot_digest("") == "local"


def test_a_key_carries_the_prefix_and_the_bots_digest_as_a_hash_tag() -> None:
    key = Keys("vy", CLIENT_ID).claim(CHAT, MESSAGE)
    assert key.startswith(f"vy:{{{bot_digest(CLIENT_ID)}}}:claim:")
    assert Keys("vy", "").claim(CHAT, MESSAGE).startswith("vy:{local}:claim:")


def test_two_bots_never_share_a_key() -> None:
    other = "33333333-3333-3333-3333-333333333333"
    assert Keys("vy", CLIENT_ID).claim(CHAT, MESSAGE) != Keys("vy", other).claim(CHAT, MESSAGE)


def test_a_key_names_no_conversation_and_no_message() -> None:
    key = Keys("vy", CLIENT_ID).claim(CHAT, MESSAGE)
    assert CHAT not in key
    assert MESSAGE not in key
    assert CLIENT_ID not in key


def test_the_two_ids_can_not_be_run_together() -> None:
    assert claim_digest("ab", "c") != claim_digest("a", "bc")
    assert claim_digest("1:a", "b") != claim_digest("1", ":ab")


# --- the store inside the process


async def test_the_local_store_forgets_a_claim_when_it_ends() -> None:
    now = [0.0]
    store = LocalStore(ttl_seconds=60, clock=lambda: now[0])
    assert await store.claim(CHAT, MESSAGE) is ClaimResult.CLAIMED
    now[0] = 59.9
    assert await store.claim(CHAT, MESSAGE) is ClaimResult.ALREADY_CLAIMED
    now[0] = 60.0
    assert await store.claim(CHAT, MESSAGE) is ClaimResult.CLAIMED
    assert len(store) == 1


async def test_the_local_store_is_bounded_and_the_oldest_gives_way() -> None:
    store = LocalStore(ttl_seconds=60, max_claims=3)
    for number in range(5):
        assert await store.claim(CHAT, str(number)) is ClaimResult.CLAIMED
    assert len(store) == 3
    assert await store.claim(CHAT, "4") is ClaimResult.ALREADY_CLAIMED
    assert await store.claim(CHAT, "0") is ClaimResult.CLAIMED


async def test_the_local_store_forgets_every_claim_that_has_ended_at_once() -> None:
    now = [0.0]
    store = LocalStore(ttl_seconds=60, clock=lambda: now[0])
    for number in range(5):
        await store.claim(CHAT, str(number))
    now[0] = 30.0
    await store.claim(CHAT, "later")
    now[0] = 60.0
    assert await store.claim(CHAT, "new") is ClaimResult.CLAIMED
    assert len(store) == 2
    assert await store.claim(CHAT, "later") is ClaimResult.ALREADY_CLAIMED


# --- the shared store when it can't be reached


class _Down(fakeredis.FakeAsyncRedis):
    async def set(self, *args: object, **kwargs: object) -> None:  # pyright: ignore[reportIncompatibleMethodOverride]  # the stand-in's signature
        raise RedisConnectionError("connection refused")


class _Slow(fakeredis.FakeAsyncRedis):
    async def set(self, *args: object, **kwargs: object) -> None:  # pyright: ignore[reportIncompatibleMethodOverride]  # the stand-in's signature
        await asyncio.sleep(5)


@pytest.mark.parametrize("client", [_Down, _Slow])
async def test_a_call_that_fails_or_runs_out_is_unavailable(
    client: type[fakeredis.FakeAsyncRedis], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("vy_agent.state.redis_store.CALL_SECONDS", 0.05)
    store = RedisStore(client(), Keys("vy", CLIENT_ID), ttl_seconds=60)
    assert await store.claim(CHAT, MESSAGE) is ClaimResult.UNAVAILABLE
    await store.close()


# --- a claim whose answer is lost


async def test_the_client_sends_no_command_a_second_time(monkeypatch: pytest.MonkeyPatch) -> None:
    client = connect(_settings(monkeypatch, VY_STATE_URL="redis://127.0.0.1:6379"))
    retry = _options(client)["retry"]
    assert isinstance(retry, Retry)
    assert retry.get_retries() == 0


async def test_a_claim_whose_answer_is_lost_is_unavailable_and_not_a_duplicate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with serve_lossy_store() as server:
        settings = _settings(monkeypatch, VY_STATE_URL=f"redis://127.0.0.1:{server.port}")
        store = RedisStore(connect(settings), Keys("vy", CLIENT_ID), ttl_seconds=60)
        server.lose_next_answer = True
        assert await store.claim(CHAT, MESSAGE) is ClaimResult.UNAVAILABLE
        # The key is set and the claim was sent once: sent again, it would have found its own
        # key and read it as another pod's.
        assert (len(server.keys), server.sets) == (1, 1)
        await store.close()


async def test_the_pod_that_lost_the_answer_handles_the_request_and_no_other_pod_does(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with serve_lossy_store() as server:
        settings = _settings(monkeypatch, VY_STATE_URL=f"redis://127.0.0.1:{server.port}")
        keys = Keys("vy", CLIENT_ID)
        shared = RedisStore(connect(settings), keys, ttl_seconds=60)
        this_pod, counts = _fallback(shared)
        server.lose_next_answer = True
        assert await this_pod.claim(CHAT, MESSAGE) is ClaimResult.CLAIMED
        assert counts.value("store_fallbacks", operation="claim") == 1
        other = RedisStore(connect(settings), keys, ttl_seconds=60)
        other_pod, _ = _fallback(other)
        assert await other_pod.claim(CHAT, MESSAGE) is ClaimResult.ALREADY_CLAIMED
        await shared.close()
        await other.close()


async def test_a_connection_the_store_closed_while_idle_is_replaced_without_a_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with serve_lossy_store() as server:
        settings = _settings(monkeypatch, VY_STATE_URL=f"redis://127.0.0.1:{server.port}")
        store = RedisStore(connect(settings), Keys("vy", CLIENT_ID), ttl_seconds=60)
        server.close_after_answer = True
        assert await store.claim(CHAT, "1") is ClaimResult.CLAIMED
        await asyncio.sleep(0.05)  # the close reaches the idle connection
        assert await store.claim(CHAT, "2") is ClaimResult.CLAIMED
        assert (server.connections, server.sets) == (2, 2)
        await store.close()


async def test_an_answer_that_comes_after_a_claim_gave_up_is_not_read_by_the_next_claim(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with serve_lossy_store() as server:
        settings = _settings(monkeypatch, VY_STATE_URL=f"redis://127.0.0.1:{server.port}")
        store = RedisStore(connect(settings), Keys("vy", CLIENT_ID), ttl_seconds=60)
        assert await store.claim(CHAT, "held") is ClaimResult.CLAIMED
        # A claim of a new ID gives up, and its answer, "claimed", is on its way.
        monkeypatch.setattr("vy_agent.state.redis_store.CALL_SECONDS", 0.05)
        server.delay_next_answer = 0.3
        assert await store.claim(CHAT, "new") is ClaimResult.UNAVAILABLE
        monkeypatch.setattr("vy_agent.state.redis_store.CALL_SECONDS", 0.5)
        # Read from the same connection, that answer would grant an ID another pod holds,
        # at once or after it has arrived.
        assert await store.claim(CHAT, "held") is ClaimResult.ALREADY_CLAIMED
        await asyncio.sleep(0.4)
        assert await store.claim(CHAT, "held") is ClaimResult.ALREADY_CLAIMED
        assert server.connections == 2
        await store.close()


# --- the fallback


def _fallback(shared: RedisStore | None) -> tuple[FallbackStore, Counts]:
    counts = Counts(strict=True)
    store = FallbackStore(shared, LocalStore(ttl_seconds=60), counts=counts, events=Events())
    return store, counts


async def test_with_no_shared_store_a_pod_is_its_own() -> None:
    store, counts = _fallback(None)
    assert store.state == "local"
    assert store.available
    assert await store.claim(CHAT, MESSAGE) is ClaimResult.CLAIMED
    assert await store.claim(CHAT, MESSAGE) is ClaimResult.ALREADY_CLAIMED
    assert counts.snapshot() == {}


async def test_a_pod_deduplicates_by_itself_while_the_store_is_down(log: CapturedLog) -> None:
    store, counts = _fallback(RedisStore(_Down(), Keys("vy", CLIENT_ID), ttl_seconds=60))
    assert store.state == "ok"
    assert await store.claim(CHAT, MESSAGE) is ClaimResult.CLAIMED
    assert await store.claim(CHAT, MESSAGE) is ClaimResult.ALREADY_CLAIMED
    assert store.state == "unavailable"
    assert not store.available
    assert counts.value("store_fallbacks", operation="claim") == 2
    assert [line["state"] for line in log.events("store")] == ["unavailable"]


async def test_a_claim_the_store_granted_is_remembered_through_an_outage(log: CapturedLog) -> None:
    server = fakeredis.FakeServer()
    keys = Keys("vy", CLIENT_ID)
    local = LocalStore(ttl_seconds=60)
    counts = Counts(strict=True)
    up = FallbackStore(
        RedisStore(fakeredis.FakeAsyncRedis(server=server), keys, ttl_seconds=60),
        local,
        counts=counts,
        events=Events(),
    )
    assert await up.claim(CHAT, MESSAGE) is ClaimResult.CLAIMED
    down = FallbackStore(
        RedisStore(_Down(), keys, ttl_seconds=60), local, counts=counts, events=Events()
    )
    assert await down.claim(CHAT, MESSAGE) is ClaimResult.ALREADY_CLAIMED


async def test_the_store_coming_back_is_logged_once(log: CapturedLog) -> None:
    server = fakeredis.FakeServer()
    keys = Keys("vy", CLIENT_ID)
    shared = RedisStore(fakeredis.FakeAsyncRedis(server=server), keys, ttl_seconds=60)
    store, _ = _fallback(shared)
    store._shared = RedisStore(_Down(), keys, ttl_seconds=60)  # pyright: ignore[reportPrivateUsage]  # the outage
    await store.claim(CHAT, "1")
    await store.claim(CHAT, "2")
    store._shared = shared  # pyright: ignore[reportPrivateUsage]  # and its end
    await store.claim(CHAT, "3")
    await store.claim(CHAT, "4")
    assert [line["state"] for line in log.events("store")] == ["unavailable", "ok"]
    assert store.state == "ok"


async def test_a_message_handled_during_an_outage_is_not_handled_again_after_it() -> None:
    server = fakeredis.FakeServer()
    keys = Keys("vy", CLIENT_ID)
    shared = RedisStore(fakeredis.FakeAsyncRedis(server=server), keys, ttl_seconds=60)
    store, _ = _fallback(shared)
    store._shared = RedisStore(_Down(), keys, ttl_seconds=60)  # pyright: ignore[reportPrivateUsage]  # the outage
    assert await store.claim(CHAT, MESSAGE) is ClaimResult.CLAIMED
    store._shared = shared  # pyright: ignore[reportPrivateUsage]  # and its end
    # The shared store never heard of the message, and grants it. The pod remembers.
    assert await store.claim(CHAT, MESSAGE) is ClaimResult.ALREADY_CLAIMED
    assert await store.claim(CHAT, "another") is ClaimResult.CLAIMED
    assert store.state == "ok"


# --- the connection Vy builds itself


def _settings(monkeypatch: pytest.MonkeyPatch, **env: str) -> Settings:
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return Settings(_env_file=None)  # pyright: ignore[reportCallIssue]  # pydantic-settings' own argument


def _options(client: redis.Redis) -> dict[str, object]:
    return client.connection_pool.connection_kwargs


def test_the_connection_verifies_the_certificate_and_the_host_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = "rediss://vy:p%40ss@redis.example.test:6380/2"
    options = _options(connect(_settings(monkeypatch, VY_STATE_URL=url)))
    assert (options["host"], options["port"], options["db"]) == ("redis.example.test", 6380, 2)
    assert (options["username"], options["password"]) == ("vy", "p@ss")
    assert options["ssl_cert_reqs"] == "required"
    assert options["ssl_check_hostname"] is True
    assert options["ssl_ca_certs"] == certifi.where()
    assert options["socket_timeout"] == 0.5
    assert options["socket_connect_timeout"] == 0.5


def test_the_connection_uses_the_authority_the_deployment_names(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    authority = tmp_path / "ca.pem"
    authority.write_text("")
    settings = _settings(
        monkeypatch,
        VY_STATE_URL="rediss://vy:pw@redis.example.test",
        VY_STATE_CA_FILE=str(authority),
    )
    options = _options(connect(settings))
    assert options["ssl_ca_certs"] == str(authority)
    assert options["port"] == 6379


def test_only_a_store_on_loopback_runs_without_tls(monkeypatch: pytest.MonkeyPatch) -> None:
    options = _options(connect(_settings(monkeypatch, VY_STATE_URL="redis://127.0.0.1:6379")))
    assert "ssl_cert_reqs" not in options
    assert options["password"] is None


def test_the_environment_can_not_loosen_the_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SSL_CERT_FILE", "/nonexistent/ca.pem")
    monkeypatch.setenv("REDIS_URL", "redis://other.example.test?ssl_cert_reqs=none")
    options = _options(
        connect(_settings(monkeypatch, VY_STATE_URL="rediss://vy:pw@redis.example.test"))
    )
    assert options["host"] == "redis.example.test"
    assert options["ssl_cert_reqs"] == "required"
    assert options["ssl_ca_certs"] == certifi.where()
