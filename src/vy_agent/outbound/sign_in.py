"""Vy's sign-in: its own client for the tokens it acts with.

Vy builds the sign-in client itself, on MSAL, and gives the Agents SDK a small object that asks it
for tokens (spec 002, research.md R5). The SDK's own MSAL connection builds its client with no
HTTP session of Vy's, so the environment's trust settings would apply to the host that is sent the
client secret (against FR-020), and its fetch of the tenant's configuration has no time limit
(research note, finding 15; FR-021).

Here the session verifies against the bundled authorities, ignores the environment's trust and
proxy settings, follows no redirect, puts a time limit on every call and talks to the sign-in host
alone. Every fetch runs in a worker thread with a time limit, since MSAL blocks, and the client is
built and the first token fetched before the pod takes anything (FR-044). A token is renewed in
the background ahead of its expiry, so that no request waits on the sign-in service.

One client serves the bot token and the Graph token. Each is asked for by its own scope, and Vy
fetches no other.
"""

import asyncio
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import certifi
import msal
import requests
from microsoft_agents.activity import Activity
from microsoft_agents.hosting.core.authorization import (
    AccessTokenProviderBase,
    AgentAuthConfiguration,
    ClaimsIdentity,
)
from requests.adapters import HTTPAdapter

from vy_agent.core.ports import Events
from vy_agent.outbound.hosts import SIGN_IN, SIGN_IN_HOST, CallGuard, HostSet, Token
from vy_agent.outbound.trust import keepalive_options, tls_context

BOT_SCOPE = "https://api.botframework.com/.default"
GRAPH_SCOPE = "https://graph.microsoft.com/.default"
SCOPES = frozenset({BOT_SCOPE, GRAPH_SCOPE})

CONNECT_SECONDS = 5.0
READ_SECONDS = 8.0
FETCH_SECONDS = (
    20.0  # one fetch, which may be several calls: the tenant's configuration, then the token
)
# A token is renewed this long before it expires, or at half its life where that is sooner, and
# never sooner than a minute after it was fetched. A tenant may give tokens that last ten minutes,
# and a fixed ten minutes ahead would make such a token due the moment it arrived: Vy would fetch
# without a pause, its secret in every call, until the sign-in service throttled it.
RENEW_BEFORE_SECONDS = 600.0
RENEW_NO_SOONER_SECONDS = 60.0
USABLE_FOR_SECONDS = 60.0  # and is not handed out with less than this left
RETRY_SECONDS = 30.0


class SignInError(Exception):
    """A token could not be fetched. `reason` is an error's code or type, never its text."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class _Adapter(HTTPAdapter):
    """Connections with Vy's TLS context and keep-alive on their sockets."""

    def init_poolmanager(self, *args: Any, **kwargs: Any) -> None:
        kwargs["ssl_context"] = tls_context()
        # urllib3's own default is TCP_NODELAY alone; keep-alive is added to it.
        kwargs["socket_options"] = [
            (socket.IPPROTO_TCP, socket.TCP_NODELAY, 1),
            *keepalive_options(),
        ]
        super().init_poolmanager(*args, **kwargs)


class SignInSession(requests.Session):
    """The HTTP session MSAL is given: the sign-in host alone, verified, with no redirect and a
    time limit on every call."""

    def __init__(self, guard: CallGuard, hosts: HostSet = SIGN_IN) -> None:
        super().__init__()
        self._guard = guard
        self._hosts = hosts
        # The environment's proxy and trust settings are not read (FR-020).
        self.trust_env = False
        self.verify = certifi.where()
        self.adapters.clear()
        self.mount("https://", _Adapter())

    def request(self, method: Any, url: Any, *args: Any, **kwargs: Any) -> requests.Response:
        self._guard.check(self._hosts, urlsplit(str(url)).hostname, Token.CLIENT_SECRET)
        kwargs["allow_redirects"] = False
        # Every call has a time limit, whatever the caller asked for (FR-021).
        kwargs["timeout"] = (CONNECT_SECONDS, READ_SECONDS)
        return super().request(method, url, *args, **kwargs)


@dataclass(frozen=True, slots=True)
class _Held:
    token: str = field(repr=False)
    expires_at: float
    renew_at: float


# What builds the HTTP session and, on it, the MSAL client: functions, so that a test can give
# stand-ins for them.
SessionFactory = Callable[[], requests.Session]
AppFactory = Callable[[requests.Session], Any]


class _Client:
    """One HTTP session and the MSAL client on it. A fetch works on the one it was handed and
    on nothing else of the sign-in, so a fetch that ran out of time, whose thread can't be
    stopped, shares nothing with the fetch that follows it."""

    def __init__(self, session: requests.Session, app_factory: AppFactory) -> None:
        self.session = session
        self._app_factory = app_factory
        self._app: Any = None

    def fetch(self, scope: str) -> dict[str, Any]:
        """One fetch from the sign-in service. It blocks, so it runs in a worker thread."""
        try:
            if self._app is None:
                self._app = self._app_factory(self.session)
            # Vy keeps the tokens itself, so MSAL's own copy is dropped and every call here
            # reaches the service.
            self._app.remove_tokens_for_client()
            return self._app.acquire_token_for_client([scope]) or {}
        finally:
            # No connection is left idle between fetches, so none can die unnoticed (finding 1).
            self.session.close()


class SignIn:
    """Fetches and keeps the tokens Vy acts with."""

    def __init__(
        self,
        *,
        client_id: str,
        tenant_id: str,
        client_secret: str,
        guard: CallGuard,
        events: Events,
        clock: Callable[[], float] = time.monotonic,
        session_factory: SessionFactory | None = None,
        app_factory: AppFactory | None = None,
    ) -> None:
        self.client_id = client_id
        self.tenant_id = tenant_id
        self._events = events
        self._clock = clock
        self._session_factory = session_factory or (lambda: SignInSession(guard))
        self._app_factory = app_factory or (
            lambda session: msal.ConfidentialClientApplication(
                client_id,
                client_credential=client_secret,
                authority=f"https://{SIGN_IN_HOST}/{tenant_id}",
                http_client=session,
            )
        )
        self._client = self._new_client()
        self._held: dict[str, _Held] = {}
        self._fetching = asyncio.Lock()
        self._state = "starting"

    @property
    def state(self) -> str:
        """`ok` or `failing`, for the pod's health; `starting` before the first token."""
        return self._state

    def _became(self, state: str) -> None:
        if state != self._state:
            self._state = state
            self._events.emit("sign_in", state=state)

    def _new_client(self) -> _Client:
        return _Client(self._session_factory(), self._app_factory)

    async def _fetch(self, scope: str) -> _Held:
        started = self._clock()
        reason: str | None = None
        result: dict[str, Any] = {}
        try:
            async with asyncio.timeout(FETCH_SECONDS):
                result = await asyncio.to_thread(self._client.fetch, scope)
        except TimeoutError:
            reason = "timeout"
            # The thread goes on until its own call ends. It keeps the client it was handed, and
            # the next fetch gets a new one.
            self._client = self._new_client()
        except Exception as error:  # MSAL and the HTTP session raise many kinds
            reason = type(error).__name__
        token = result.get("access_token")
        if reason is None and not token:
            code = result.get("error")
            reason = (
                code if isinstance(code, str) and code.replace("_", "").isalnum() else "no_token"
            )
        seconds = round(self._clock() - started, 2)
        if reason is not None or not isinstance(token, str):
            self._events.emit(
                "token", level="warning", state="failed", error=reason, seconds=seconds
            )
            self._became("failing")
            raise SignInError(reason or "no_token")
        lifetime = result.get("expires_in")
        expires_in = (
            float(lifetime) if isinstance(lifetime, (int, float)) and lifetime > 0 else 300.0
        )
        self._events.emit("token", state="fetched", seconds=seconds)
        self._became("ok")
        now = self._clock()
        ahead = min(RENEW_BEFORE_SECONDS, expires_in / 2)
        renew_at = max(now + expires_in - ahead, now + RENEW_NO_SOONER_SECONDS)
        held = _Held(token, expires_at=now + expires_in, renew_at=renew_at)
        self._held[scope] = held
        return held

    async def start(self) -> None:
        """Builds the client and fetches the first bot token, before the pod takes anything."""
        async with self._fetching:
            await self._fetch(BOT_SCOPE)

    async def token(self, scope: str) -> str:
        """A token for one of Vy's two scopes: the one it holds, or a new one when that is spent."""
        if scope not in SCOPES:
            raise SignInError("unknown_scope")
        held = self._held.get(scope)
        if held is not None and held.expires_at - self._clock() > USABLE_FOR_SECONDS:
            return held.token
        async with self._fetching:
            held = self._held.get(scope)
            if held is not None and held.expires_at - self._clock() > USABLE_FOR_SECONDS:
                return held.token
            return (await self._fetch(scope)).token

    def _renew_in(self) -> float:
        """Seconds until the first held token is due for renewal."""
        if not self._held:
            return RETRY_SECONDS
        soonest = min(held.renew_at for held in self._held.values())
        return max(soonest - self._clock(), 0.0)

    async def keep_fresh(self, sleep: Callable[[float], Any] = asyncio.sleep) -> None:
        """Renews each held token ahead of its expiry, until cancelled. A renewal that fails is
        tried again; the token it was to replace stays in use while it lasts."""
        while True:
            await sleep(self._renew_in())
            failed = False
            for scope, held in list(self._held.items()):
                if held.renew_at <= self._clock():
                    try:
                        async with self._fetching:
                            await self._fetch(scope)
                    except SignInError:
                        failed = True
            if failed:
                await sleep(RETRY_SECONDS)


class _BotTokens(AccessTokenProviderBase):
    """The Agents SDK's token provider, on Vy's sign-in."""

    def __init__(self, sign_in: SignIn) -> None:
        self._sign_in = sign_in

    @property
    def configuration(self) -> AgentAuthConfiguration:
        return AgentAuthConfiguration(
            client_id=self._sign_in.client_id, tenant_id=self._sign_in.tenant_id
        )

    async def get_access_token(
        self, resource_url: str, scopes: list[str], force_refresh: bool = False
    ) -> str:
        del force_refresh  # Vy renews ahead of expiry by itself
        scope = scopes[0] if scopes else f"{resource_url.rstrip('/')}/.default"
        return await self._sign_in.token(scope)

    def get_token_credential(self) -> Any:
        raise NotImplementedError("Vy hands out tokens by scope, and no credential object")

    # Vy acts as itself alone: it signs no user in and has no agentic identity in this feature.

    async def acquire_token_on_behalf_of(self, scopes: list[str], user_assertion: str) -> str:
        raise NotImplementedError

    async def get_agentic_application_token(
        self, tenant_id: str, agent_app_instance_id: str
    ) -> str | None:
        raise NotImplementedError

    async def get_agentic_instance_token(
        self, tenant_id: str, agent_app_instance_id: str
    ) -> tuple[str, str]:
        raise NotImplementedError

    async def get_agentic_user_token(
        self, tenant_id: str, agent_app_instance_id: str, agentic_user_id: str, scopes: list[str]
    ) -> str | None:
        raise NotImplementedError


class SignInConnections:
    """The Agents SDK's `Connections`, with the one connection Vy has."""

    def __init__(self, sign_in: SignIn) -> None:
        self._provider = _BotTokens(sign_in)

    def get_connection(self, connection_name: str) -> AccessTokenProviderBase:
        del connection_name
        return self._provider

    def get_default_connection(self) -> AccessTokenProviderBase:
        return self._provider

    def get_token_provider(
        self, claims_identity: ClaimsIdentity, service_url: str
    ) -> AccessTokenProviderBase:
        del claims_identity, service_url
        return self._provider

    def get_token_provider_from_activity(
        self, claims_identity: ClaimsIdentity, activity: Activity
    ) -> AccessTokenProviderBase:
        del claims_identity, activity
        return self._provider

    def get_default_connection_configuration(self) -> AgentAuthConfiguration:
        return self._provider.configuration
