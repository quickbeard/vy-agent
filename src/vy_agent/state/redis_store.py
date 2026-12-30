"""The shared store, on Redis.

Vy builds the connection itself from the parts of `VY_STATE_URL`, and never hands the URL to the
client: the client reads options from a URL's query string, such as the one that turns certificate
verification off, and they would override what Vy passes (spec 002, FR-024; research.md, R9). The
certificate and the host name are both verified, against the file `VY_STATE_CA_FILE` names or
against the bundled authorities. Only a store on loopback may run without TLS.

Every call has a time limit. A call that fails or runs out is "the store is unavailable" for that
call, and the caller falls back as its requirement says. The client sends no command a second time.
By default it would, after a connection that broke or ran out of time, and a claim sent twice
finds its own key: the pod that made the claim would read it as another pod's and drop the request.
A connection the store closed while it was idle is still replaced before a command is sent on it.
"""

import asyncio
from urllib.parse import unquote, urlsplit

import certifi
import redis.asyncio as redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError

from vy_agent.core.ports import ClaimResult
from vy_agent.outbound.trust import forget_key_log
from vy_agent.settings import Settings, is_loopback
from vy_agent.state.keys import Keys

CALL_SECONDS = 0.5


def connect(settings: Settings) -> redis.Redis:
    """The Redis client for these settings. Nothing is sent until the first call."""
    forget_key_log()  # the client builds its own TLS context, at its first connection
    parts = urlsplit(settings.state_url.get_secret_value())
    host = parts.hostname or ""
    database = int(parts.path.lstrip("/") or 0)
    options: dict[str, object] = {}
    if parts.scheme == "rediss" or not is_loopback(host):
        options = {
            "ssl": True,
            "ssl_cert_reqs": "required",
            "ssl_check_hostname": True,
            "ssl_ca_certs": str(settings.state_ca_file or certifi.where()),
        }
    return redis.Redis(
        host=host,
        port=parts.port or 6379,
        db=database,
        username=unquote(parts.username) if parts.username else None,
        password=unquote(parts.password) if parts.password else None,
        socket_timeout=CALL_SECONDS,
        socket_connect_timeout=CALL_SECONDS,
        retry=Retry(NoBackoff(), 0),
        **options,  # pyright: ignore[reportArgumentType]  # the client's keyword options, as a mapping
    )


class RedisStore:
    """`StateStore` on a Redis client."""

    def __init__(self, client: redis.Redis, keys: Keys, *, ttl_seconds: float) -> None:
        self._client = client
        self._keys = keys
        self._ttl_ms = int(ttl_seconds * 1000)

    async def claim(self, conversation_id: str, activity_id: str) -> ClaimResult:
        key = self._keys.claim(conversation_id, activity_id)
        try:
            async with asyncio.timeout(CALL_SECONDS):
                claimed = await self._client.set(key, "1", nx=True, px=self._ttl_ms)
        except (RedisError, OSError, TimeoutError):
            return ClaimResult.UNAVAILABLE
        return ClaimResult.CLAIMED if claimed else ClaimResult.ALREADY_CLAIMED

    async def close(self) -> None:
        await self._client.aclose()
