"""The client Vy's replies go through, which keeps its connection to the reply host.

As shipped, the Agents SDK opens a new HTTP session for each turn, so every reply pays for a new
connection to Teams (research note, question 8's run). Vy gives the SDK's adapter this factory
instead (spec 002, FR-021; research.md, R6). For each turn it builds the SDK's own Teams connector
client, with a session on one connector that outlives the turn: closing the turn's session, as
the SDK does, leaves the connection to the reply host open for the next.

The connector verifies against the bundled authorities, sets keep-alive on its sockets, and drops
a connection left idle for 20 s. Each call has a time limit, and no redirect is followed. The
reply address is checked against the allowed hosts before a client is built, and the host of
every request the client then makes is checked again before it is sent (FR-019), so the bot
token goes nowhere else.
"""

import socket
from typing import Any

import aiohttp
from microsoft_agents.hosting.core.authorization import ClaimsIdentity
from microsoft_agents.hosting.core.connector.teams import TeamsConnectorClient
from microsoft_agents.hosting.core.turn_context import TurnContext

from vy_agent.outbound.hosts import CallGuard, HostSet, RefusedCallError, Token
from vy_agent.outbound.sign_in import BOT_SCOPE, SignIn
from vy_agent.outbound.trust import set_keepalive, tls_context

IDLE_SECONDS = 20.0
CALL_SECONDS = 8.0
CONNECT_SECONDS = 5.0


def _socket_with_keepalive(address: Any) -> socket.socket:
    """A socket for the connector, with keep-alive set (research note, finding 1)."""
    family, kind, protocol = address[0], address[1], address[2]
    connection = socket.socket(family=family, type=kind, proto=protocol)
    connection.setblocking(False)
    set_keepalive(connection)
    return connection


class _NoUserTokens:
    """The SDK's adapter asks for a user-token client on every turn. Vy signs no user in in this
    feature (the spec's assumptions), so it is given this, which holds nothing and calls nothing."""

    async def close(self) -> None:
        return None


class ReplyClients:
    """The Agents SDK's client factory, on one connector that keeps its connections."""

    def __init__(
        self, *, sign_in: SignIn | None, guard: CallGuard, hosts: HostSet, local_mode: bool
    ) -> None:
        self._sign_in = sign_in
        self._guard = guard
        self._hosts = hosts
        self._local_mode = local_mode
        self._connector: aiohttp.TCPConnector | None = None
        watch = aiohttp.TraceConfig()
        watch.on_request_start.append(self._check_request)
        watch.on_request_redirect.append(self._refuse_redirect)
        self._traces = [watch]

    async def _check_request(self, session: object, context: object, params: Any) -> None:
        """Every request of a turn's session, before it is sent: a session with a base address
        still sends a request with a whole address of its own wherever that address points."""
        del session, context
        token = None if self._local_mode else Token.BOT
        self._guard.check(self._hosts, params.url.host, token)

    async def _refuse_redirect(self, session: object, context: object, params: Any) -> None:
        del session, context
        raise self._guard.refuse(
            self._hosts,
            params.response.headers.get("Location", "").partition("//")[2].partition("/")[0],
        )

    def _shared(self) -> aiohttp.TCPConnector:
        if self._connector is None or self._connector.closed:
            self._connector = aiohttp.TCPConnector(
                ssl=tls_context(),
                keepalive_timeout=IDLE_SECONDS,
                socket_factory=_socket_with_keepalive,
            )
        return self._connector

    async def create_connector_client(
        self,
        context: TurnContext | None,
        claims_identity: ClaimsIdentity,
        service_url: str,
        audience: str,
        scopes: list[str] | None = None,
        use_anonymous: bool = False,
    ) -> TeamsConnectorClient:
        del context, claims_identity, audience, scopes
        self._guard.reply_address(service_url, self._hosts, local_mode=self._local_mode)
        token = ""
        if self._sign_in is not None and not use_anonymous and not self._local_mode:
            token = await self._sign_in.token(BOT_SCOPE)
        session = aiohttp.ClientSession(
            base_url=service_url if service_url.endswith("/") else service_url + "/",
            connector=self._shared(),
            connector_owner=False,
            timeout=aiohttp.ClientTimeout(total=CALL_SECONDS, connect=CONNECT_SECONDS),
            trace_configs=self._traces,
            trust_env=False,
        )
        return TeamsConnectorClient(endpoint=service_url, token=token, session=session)

    async def create_user_token_client(
        self, context: TurnContext, claims_identity: ClaimsIdentity, use_anonymous: bool = False
    ) -> Any:
        del context, claims_identity, use_anonymous
        return _NoUserTokens()

    async def close(self) -> None:
        """Closes the shared connector, when the pod stops."""
        if self._connector is not None:
            await self._connector.close()
            self._connector = None


__all__ = ["RefusedCallError", "ReplyClients"]
