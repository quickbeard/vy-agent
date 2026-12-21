"""Teams socket mode for the Microsoft 365 Agents SDK: the seam between the two.

Microsoft ships socket mode only in its Teams SDK. Its transport, copied into `socket_mode/` (see
its README), opens one socket per region and hands each envelope to a callback; Microsoft's own
`adapter.py` then runs it through the Teams SDK. This module does that job for the Agents SDK:
envelope in, an `Activity` through the Agents SDK's pipeline, reply frame out.

A socket-mode activity carries no token to validate: Teams opens the socket only after the
negotiate call presented the bot's own credentials, so the connection is the authentication. The
claims built here say only which bot the activity is for, so that the Agents SDK picks the bot's
own connection for its replies. Where replies may go is checked here, before the pipeline runs.
"""

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from contextvars import ContextVar
from dataclasses import dataclass

import httpx2
import socket_mode.geo_socket as geo_socket_module
from microsoft_agents.activity import Activity
from microsoft_agents.hosting.core import (
    AuthenticationConstants,
    ClaimsIdentity,
    HttpAdapterBase,
    TurnContext,
)
from microsoft_agents.hosting.core.authorization import Connections
from microsoft_agents.hosting.core.security import OutboundHostValidator
from socket_mode.envelope import build_reply_frame, is_invoke_envelope, read_envelope_activity
from socket_mode.geo_socket import GeoSocket
from socket_mode.transport import (
    DEFAULT_GEOS,
    TOKEN_REFRESH_MARGIN,
    SocketModeTransport,
    SocketModeTransportOptions,
)
from socket_mode.types import (
    SOCKET_MODE_PROTOCOL_VERSION,
    ReplyFrame,
    SocketActivityEnvelope,
    SocketModeCallbacks,
)

# This module's warnings name only an envelope and an error's type, never its text, which can quote
# message content. The copied transport logs to its own logger, which can include connection URLs.
logger = logging.getLogger(__name__)

BOT_FRAMEWORK = AuthenticationConstants.AGENTS_SDK_SCOPE  # https://api.botframework.com
DEADLINE_MARGIN = 2.0  # seconds kept back from an envelope's deadline, for the reply frame itself

Turn = Callable[[TurnContext], Awaitable[None]]

# The region whose socket delivered the activity being handled, for the code it runs, and that
# socket's generation: the transport numbers a region's connections 1, 2, 3, ... as it renews them.
current_region: ContextVar[str | None] = ContextVar("current_region", default=None)
current_generation: ContextVar[int | None] = ContextVar("current_generation", default=None)

REPLACES_HEADER = "x-ms-socket-replaces-connection-id"
DEFAULT_HANDOFF = geo_socket_module.CONNECTION_HANDOFF_SECONDS


@dataclass
class SwapExperiment:
    """How the sockets are renewed, for the handover experiment (research note, finding 11).

    The transport renews a socket shortly before its negotiate token expires, about every nine
    minutes: the new connection names the one it replaces, and the old one stays open for a
    handoff time. The experiment renews every `period` seconds instead, and can leave the name
    out, to see which of the two keeps messages from being lost.
    """

    label: str = "-"
    period: float | None = None  # seconds between renewals; None: the transport's own timing
    name_replaced: bool = True  # whether a new connection names the one it replaces
    token_lifetime: float = 600.0  # the negotiate token's lifetime, as the service last gave it


class RegionTransport(SocketModeTransport):
    """The copied transport, noting which region's socket each activity came through."""

    swap: SwapExperiment

    @property
    def token_refresh_margin(self) -> float:
        # The transport renews a socket this long before its token expires. A margin of nearly
        # the token's whole lifetime makes it renew every `period` seconds.
        if self.swap.period is None:
            return TOKEN_REFRESH_MARGIN
        return max(self.swap.token_lifetime - self.swap.period, 0.0)

    async def dispatch(
        self, geo_socket: GeoSocket, generation: int, envelope: SocketActivityEnvelope
    ) -> ReplyFrame | None:
        current_region.set(geo_socket.geo)
        current_generation.set(generation)
        return await super().dispatch(geo_socket, generation, envelope)

    def generation_of(self, geo: str) -> int | None:
        """The generation of a region's serving connection, read from the copied transport."""
        for geo_socket in getattr(self, "_geos", []):
            if geo_socket.geo == geo:
                return getattr(getattr(geo_socket, "_active", None), "generation", None)
        return None


class SocketAdapter(HttpAdapterBase):
    """The Agents SDK's adapter, fed by sockets instead of HTTP requests."""

    def reply_host_allowed(self, service_url: str | None) -> bool:
        return bool(service_url) and self._host_validator.is_allowed(service_url or "")


class SocketModeHost:
    """Receives Teams activities over socket mode and runs them through the Agents SDK."""

    def __init__(
        self,
        *,
        app_id: str,
        connections: Connections,
        on_turn: Turn,
        host_validator: OutboundHostValidator,
        callbacks: SocketModeCallbacks | None = None,
        geos: Sequence[str] = DEFAULT_GEOS,
    ) -> None:
        self.app_id = app_id
        self._connections = connections
        self._on_turn = on_turn
        self.adapter = SocketAdapter(connection_manager=connections, host_validator=host_validator)
        self.swap = SwapExperiment()
        self._restarting = False
        # The negotiate calls go through this client, so that the experiment can leave out the
        # header that names the replaced connection, and learn the token's lifetime. Idle
        # connections are dropped after 20 s: some networks kill them silently (finding 1).
        negotiate_client = httpx2.AsyncClient(
            limits=httpx2.Limits(keepalive_expiry=20),
            event_hooks={"request": [self._before_negotiate], "response": [self._after_negotiate]},
        )
        self.transport = RegionTransport(
            SocketModeTransportOptions(geos=tuple(geos)),
            get_bot_token=self.bot_token,
            on_activity=self.handle_envelope,
            callbacks=callbacks,
            http_client=negotiate_client,
            logger=logging.getLogger("socket_mode"),
        )
        self.transport.swap = self.swap

    async def _before_negotiate(self, request: httpx2.Request) -> None:
        if not self.swap.name_replaced and REPLACES_HEADER in request.headers:
            del request.headers[REPLACES_HEADER]

    async def _after_negotiate(self, response: httpx2.Response) -> None:
        # The service's negotiate answer says how long its token lasts (`expiresIn`, in seconds).
        # A refusal, such as a 429 when sockets are renewed too often, is worth a line: the
        # copied transport retries it, and its own log is switched off.
        if not response.is_success:
            logger.warning(
                "socket-mode: negotiate answered HTTP %s (Retry-After: %s)",
                response.status_code,
                response.headers.get("Retry-After", "-"),
            )
        if response.is_success:
            await response.aread()
            with contextlib.suppress(ValueError, AttributeError):
                lifetime = response.json().get("expiresIn")
                if isinstance(lifetime, (int, float)) and lifetime > 0:
                    self.swap.token_lifetime = float(lifetime)

    def set_swap(
        self, label: str, *, period: float | None, name_replaced: bool, handoff: float
    ) -> None:
        """Changes how sockets are renewed from the next renewal on (see SwapExperiment).

        `handoff` is how long a replaced connection stays open. It is a constant of the copied
        transport, read each time a connection is retired, so it is set there.
        """
        self.swap.label, self.swap.period, self.swap.name_replaced = label, period, name_replaced
        geo_socket_module.CONNECTION_HANDOFF_SECONDS = handoff

    async def restart(self) -> None:
        """Closes every socket and opens new ones, so that a new renewal period applies at once.

        Otherwise it would apply only after the next renewal, up to nine minutes away.
        """
        self._restarting = True
        await self.transport.stop()

    async def bot_token(self) -> str:
        """The bot's own token, which the negotiate call presents to open each socket."""
        provider = self._connections.get_default_connection()
        return await provider.get_access_token(BOT_FRAMEWORK, [f"{BOT_FRAMEWORK}/.default"])

    async def serve(self) -> None:
        """Opens one socket per region and serves until stopped or cancelled."""
        try:
            while True:
                await self.transport.start()
                await self.transport.stop_event.wait()
                await self.transport.wait_for_shutdown()
                if not self._restarting:
                    return
                self._restarting = False
        except asyncio.CancelledError:
            await self.transport.stop()
            raise

    def claims(self, activity: Activity) -> ClaimsIdentity:
        # What a Bot Service token would have said: issued by Bot Framework, for this bot. With no
        # version claim it isn't an agent-to-agent call, so replies use the Bot Framework scope.
        return ClaimsIdentity(
            {
                AuthenticationConstants.AUDIENCE_CLAIM: self.app_id,
                "iss": BOT_FRAMEWORK,
                "serviceurl": activity.service_url or "",
            },
            authentication_type="SocketMode",
        )

    async def handle_envelope(self, envelope: SocketActivityEnvelope) -> ReplyFrame | None:
        """Runs one envelope through the pipeline and builds the frame to reply with."""
        received_at = int(time.time() * 1000)

        def reply(status: int, body: object = None) -> ReplyFrame:
            return build_reply_frame(
                envelope, bot_key=self.app_id, status=status, body=body, received_at=received_at
            )

        declared = envelope.protocol_version
        if declared is not None and declared > SOCKET_MODE_PROTOCOL_VERSION:
            # A newer protocol may change what a reply means, so it is refused before any work.
            return reply(400, {"error": f"unsupported protocolVersion {declared}"})
        raw = read_envelope_activity(envelope)
        if raw is None:
            return None
        invoke = is_invoke_envelope(envelope)
        try:
            activity = Activity.model_validate(dict(raw))
        except ValueError:
            logger.warning("socket-mode: envelope %s held no valid activity", envelope.envelope_id)
            return reply(400)
        if not activity.type or not activity.conversation or not activity.conversation.id:
            return reply(400)
        if not self.adapter.reply_host_allowed(activity.service_url):
            # Replies would carry the bot's token there, so the turn never runs.
            logger.warning(
                "socket-mode: reply host not allowed on envelope %s", envelope.envelope_id
            )
            return reply(403)

        budget = (envelope.deadline_ms or 25_000) / 1000 - DEADLINE_MARGIN
        try:
            async with asyncio.timeout(max(budget, 1.0)):
                response = await self.adapter.process_activity(
                    self.claims(activity), activity, self._on_turn
                )
        except TimeoutError:
            logger.warning("socket-mode: envelope %s ran past its deadline", envelope.envelope_id)
            return reply(504)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.warning(
                "socket-mode: turn failed on envelope %s: %s",
                envelope.envelope_id,
                type(error).__name__,
            )
            return reply(500, {"error": "bot handler error"} if invoke else None)

        if invoke:
            return reply(response.status if response else 501, response.body if response else None)
        return reply(200)
