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
import dataclasses
import logging
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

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
from socket_mode.signalr import SignalRProtocolError
from socket_mode.transport import (
    DEFAULT_GEOS,
    SOCKET_MODE_NEGOTIATE_HOST,
    TOKEN_REFRESH_MARGIN,
    SocketModeTransport,
    SocketModeTransportOptions,
)
from socket_mode.types import (
    SOCKET_MODE_PROTOCOL_VERSION,
    ReplyFrame,
    SocketActivityEnvelope,
    SocketConnection,
    SocketConnectionHandlers,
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
current_envelope: ContextVar[str | None] = ContextVar("current_envelope", default=None)

REPLACES_HEADER = "x-ms-socket-replaces-connection-id"
DEFAULT_HANDOFF = geo_socket_module.CONNECTION_HANDOFF_SECONDS
ENDED_KEPT = 8  # connections whose end is remembered until their region reports it
ANSWERED_KEPT = 5000  # activity IDs whose answer's time is remembered, for a second copy


@dataclass
class Watch:
    """What one connection has received: when anything last arrived, and its longest silence.

    The transport declares a socket lost after its server timeout with nothing received, so a
    connection can be dead that long before its pod knows (research note, finding 13). How often
    the service sends anything on an idle connection says how low that timeout can go.
    """

    region: str | None
    connection: object
    made: float = dataclasses.field(default_factory=time.monotonic)
    last: float | None = None  # when anything last arrived
    frames: int = 0  # since the last count
    longest: float = 0.0  # the longest silence between two arrivals, since the last count
    ended: bool = False

    def frame(self) -> None:
        now = time.monotonic()
        if self.last is not None:
            self.longest = max(self.longest, now - self.last)
        self.last = now
        self.frames += 1

    def gone(self, now: float) -> bool:
        # A replaced connection is closed without a callback, so its being open is asked too.
        closed = not getattr(self.connection, "is_open", False)
        return self.ended or (closed and now - self.made > 60)


def cause_of(error: Exception | None) -> str:
    """How a connection ended, from the error's type alone: its text can quote the service.

    A silence costs the messages of the whole server timeout, since the pod didn't know. A close,
    by a message from the service or by the socket itself, is known at once.
    """
    if isinstance(error, TimeoutError):
        return "silence"  # `ended` calls it a timeout unless the connection was silent that long
    if isinstance(error, SignalRProtocolError) or hasattr(error, "rcvd"):
        return "closed"
    return "unknown" if error is None else "error"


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

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._watches: list[Watch] = []
        self._ended: list[tuple[Exception | None, Watch, float]] = []
        # What the bot is told, so that a message missing against Graph's list can be placed: a
        # connection being made, an activity frame as it arrives, and an activity the copied
        # transport refuses, which it does without a line (research note, finding 15).
        self.on_connecting: Callable[..., None] | None = None
        self.on_arrival: Callable[..., None] | None = None
        self.on_refused: Callable[..., None] | None = None

    def create_connection(
        self, negotiate_url: str, handlers: SocketConnectionHandlers
    ) -> SocketConnection:
        """The copied transport's connection, watched: what arrives on it, and how it ends."""
        region = next(
            (
                geo_socket.geo
                for geo_socket in getattr(self, "_geos", [])
                if getattr(geo_socket, "_negotiate_url", None) == negotiate_url
            ),
            None,
        )
        on_closed = handlers.on_closed
        if self.on_connecting is not None:
            # A renewal names the connection it replaces; a first connection, a reconnect and a
            # takeover's connection come without that callback.
            self.on_connecting(
                region=region, renewal=handlers.get_connection_id_to_replace is not None
            )

        def closed(error: Exception | None) -> None:
            watch.ended = True
            self._ended.append((error, watch, time.monotonic()))
            del self._ended[:-ENDED_KEPT]
            on_closed(error)

        connection = super().create_connection(
            negotiate_url, dataclasses.replace(handlers, on_closed=closed)
        )
        watch = Watch(region, connection)
        # Every frame after the handshake passes through this method of the copied connection,
        # the service's pings included.
        handle = getattr(connection, "_handle_hub_message", None)
        if handle is not None:

            def watched(message: object, *, received_at: float | None = None) -> None:
                watch.frame()
                self._arrived(region, connection, message)
                handle(message, received_at=received_at)

            setattr(connection, "_handle_hub_message", watched)  # noqa: B010  # not in its type
        self._watches.append(watch)
        return connection

    def _arrived(self, region: str | None, connection: object, message: object) -> None:
        """Tells the bot of an activity frame as it arrives, before the copied connection handles
        it: the envelope's and the activity's IDs and the activity's type, never its content, and
        whether the connection's ready frame has come. The copied transport hands on only what
        arrives on a connection that is ready, and drops the rest without a line.
        """
        if self.on_arrival is None:
            return
        try:
            if not isinstance(message, Mapping) or message.get("type") != 1:
                return
            target, arguments = message.get("target"), message.get("arguments")
            if not isinstance(target, str) or target.lower() != "activity":
                return
            argument = arguments[0] if isinstance(arguments, list) and arguments else None
            fields = argument if isinstance(argument, Mapping) else {}

            def field(source: Mapping[str, object], name: str) -> object:
                # The service spells a field in camelCase or in PascalCase.
                return source.get(name, source.get(name[:1].upper() + name[1:]))

            activity = field(fields, "payload")
            if not isinstance(activity, Mapping):
                activity = field(fields, "activity")
            if not isinstance(activity, Mapping):
                activity = {}
            ready = getattr(connection, "_ready", None)
            identifier, kind = activity.get("id"), activity.get("type")
            envelope = field(fields, "envelopeId")
            self.on_arrival(
                envelope=envelope if isinstance(envelope, str) else None,
                activity=identifier if isinstance(identifier, str) else None,
                kind=kind if isinstance(kind, str) else None,
                region=region,
                ready=bool(ready is not None and ready.done()),
            )
        except Exception as error:  # a frame the bot can't describe is still handled
            logger.warning("socket-mode: an arriving frame wasn't logged: %s", type(error).__name__)

    def ended(self, error: Exception | None) -> dict[str, object]:
        """How the connection that ended with this error ended, for the `socket lost` line: the
        cause, the error's type, the close code if the socket gave one, and how long the
        connection had been silent. No text of the error.
        """
        details: dict[str, object] = {
            "cause": cause_of(error),
            "error": type(error).__name__ if error is not None else None,
            "code": getattr(getattr(error, "rcvd", None), "code", None),
        }
        silent: float | None = None
        for seen, watch, at in reversed(self._ended):
            if seen is error:
                silent = at - watch.last if watch.last is not None else None
                details["silent_s"] = round(silent, 1) if silent is not None else None
                break
        # A timeout is a silence only if nothing had arrived for the server timeout: one while
        # connecting, or of some other wait, is not a connection that was dead unnoticed.
        if details["cause"] == "silence" and (
            silent is None or silent < self._options.server_timeout - 0.5
        ):
            details["cause"] = "timeout"
        return details

    def frame_stats(self) -> dict[str, tuple[int, int, float]]:
        """Per region, since the last call: the connections watched, the frames they received and
        the longest silence between two frames on one connection.
        """
        now = time.monotonic()
        stats: dict[str, tuple[int, int, float]] = {}
        for watch in self._watches:
            region = watch.region or "?"
            connections, frames, longest = stats.get(region, (0, 0, 0.0))
            stats[region] = (connections + 1, frames + watch.frames, max(longest, watch.longest))
            watch.frames, watch.longest = 0, 0.0
        self._watches = [watch for watch in self._watches if not watch.gone(now)]
        return stats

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
        if self.on_refused is not None and not geo_socket.can_dispatch(generation):
            # The copied transport returns nothing for it and logs nothing: the connection isn't
            # the region's serving one yet, or no longer, or the transport is stopping.
            self.on_refused(
                envelope=envelope.envelope_id,
                region=geo_socket.geo,
                gen=generation,
                serving=self.generation_of(geo_socket.geo),
                accepting=self.accepting,
            )
        return await super().dispatch(geo_socket, generation, envelope)

    def connection_ids(self) -> dict[str, str]:
        """Each region's serving connection's ID, as the service named it when it was ready."""
        ids = {}
        for geo_socket in getattr(self, "_geos", []):
            connection = getattr(getattr(geo_socket, "_active", None), "connection", None)
            if connection is not None and connection.is_open and connection.connection_id:
                ids[geo_socket.geo] = connection.connection_id
        return ids

    async def drain(self, seconds: float) -> None:
        """Waits as the transport does before it closes a replaced connection: at least `seconds`,
        and until each serving connection's in-flight messages are answered, up to their deadlines.
        """
        not_before = time.monotonic() + seconds
        connections = [
            geo_socket._active.connection
            for geo_socket in getattr(self, "_geos", [])
            if getattr(geo_socket, "_active", None) is not None
        ]
        await asyncio.gather(*(connection.wait_for_drain(not_before) for connection in connections))

    def in_flight(self) -> int:
        """How many messages the serving connections are still handling."""
        return sum(
            len(getattr(getattr(geo_socket._active, "connection", None), "_inflight", ()))
            for geo_socket in getattr(self, "_geos", [])
            if getattr(geo_socket, "_active", None) is not None
        )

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


class HandoverError(Exception):
    """A pod can't take connections over: it holds some, or its new connections failed."""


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
        # The handover between pods: a parked host holds no connections and waits to be handed
        # some (`take_over`) or told to connect again (`rejoin`). `_replacing` holds, while a
        # takeover connects, the connection ID each region's new connection names as replaced.
        self._may_connect = asyncio.Event()
        self._may_connect.set()
        self._parked = asyncio.Event()  # set only while the serve loop waits, holding nothing
        self._replacing: dict[str, str] = {}
        self._start_failed: Exception | None = None
        self._start_finished = asyncio.Event()
        # For the handover on a stop: when the last envelope arrived, and a callback told the
        # ID of a message whose handling a close cancelled.
        self._last_arrival = time.monotonic()
        self.on_cancelled: Callable[[str | None], None] | None = None
        self._answered: dict[str, float] = {}  # when each activity's handler returned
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
        # A takeover's first connection in a region names another pod's: the service negotiate
        # call goes to `<region>.botapi.skype.com`, the SignalR calls after it elsewhere.
        region, _, rest = (request.url.host or "").partition(".")
        named = self._replacing.get(region) if rest == SOCKET_MODE_NEGOTIATE_HOST else None
        if named and REPLACES_HEADER not in request.headers:
            request.headers[REPLACES_HEADER] = named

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

    @property
    def holding(self) -> bool:
        """Whether this host holds connections, or is connecting or closing them: not parked."""
        return not self._parked.is_set()

    async def park(self, *, handoff: float) -> float:
        """Closes every connection after a handoff wait, and connects again only when told to.

        The connections go on handling for `handoff` seconds and until their in-flight messages
        are answered (`RegionTransport.drain`), as a replaced connection does in the transport.
        Returns how long that took.
        """
        started = time.monotonic()
        self._may_connect.clear()
        await self.transport.drain(handoff)
        drained = time.monotonic() - started
        self._restarting = True
        await self.transport.stop()
        await self._parked.wait()
        return drained

    def start_parked(self) -> None:
        """Before `serve`: the host opens no connection until handed some or told to rejoin."""
        self._may_connect.clear()

    async def park_when_quiet(
        self, *, quiet: float, most: float, before_close: Callable[[], None] | None = None
    ) -> tuple[float, bool]:
        """Closes every connection once they have gone quiet, after their handover.

        Quiet means `quiet` seconds with no envelope arriving and no message still being
        handled. The wait ends after `most` seconds whatever arrives. Returns how long it took
        and whether that limit forced the close. `before_close` is called once the wait is over,
        while the connections are still open.
        """
        started = time.monotonic()
        self._may_connect.clear()
        forced = False
        while True:
            now = time.monotonic()
            idle = now - max(self._last_arrival, started)
            left = most - (now - started)
            if idle >= quiet and not self.transport.in_flight():
                break
            if left <= 0:
                forced = True
                break
            await asyncio.sleep(min(max(quiet - idle, 0.05), left, 0.25))
        waited = time.monotonic() - started
        if before_close is not None:
            before_close()
        self._restarting = True
        await self.transport.stop()
        await self._parked.wait()
        return waited, forced

    async def take_over(self, ids: dict[str, str], *, within: float = 45.0) -> None:
        """Opens one connection per region, each naming `ids[region]` as the one it replaces.

        Only while parked: a host that holds connections refuses, so no caller can make it hold
        more. Returns once every region is ready; raises HandoverError if they failed, and the
        host is then parked again.
        """
        if self.holding:
            raise HandoverError("holding connections")
        await self._connect(dict(ids), within=within)

    async def rejoin(self, *, within: float = 45.0) -> None:
        """Connects a parked host again, naming no connection."""
        if not self.holding:
            await self._connect({}, within=within)

    async def _connect(self, ids: dict[str, str], *, within: float) -> None:
        self._replacing, self._start_failed = ids, None
        self._start_finished.clear()
        self._parked.clear()
        self._may_connect.set()
        try:
            async with asyncio.timeout(within):
                await self._start_finished.wait()
        except TimeoutError:
            raise HandoverError("not ready in time") from None
        if self._start_failed is not None:
            raise HandoverError(type(self._start_failed).__name__)

    async def bot_token(self) -> str:
        """The bot's own token, which the negotiate call presents to open each socket."""
        provider = self._connections.get_default_connection()
        return await provider.get_access_token(BOT_FRAMEWORK, [f"{BOT_FRAMEWORK}/.default"])

    async def serve(self) -> None:
        """Opens one socket per region and serves until stopped or cancelled."""
        try:
            while True:
                if not self._may_connect.is_set():
                    # Parked: until handed connections (`take_over`) or told to rejoin.
                    self._parked.set()
                    await self._may_connect.wait()
                try:
                    await self.transport.start()
                except Exception as error:
                    if not self._start_finished.is_set() and self._replacing:
                        # A takeover that failed leaves this host parked; the other pod keeps
                        # its connections. Any other start that fails ends the bot, as before.
                        self._start_failed = error
                        self._may_connect.clear()
                        continue
                    raise
                finally:
                    self._replacing = {}
                    self._start_finished.set()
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
        self._last_arrival = time.monotonic()
        current_envelope.set(envelope.envelope_id)

        def reply(status: int, body: object = None) -> ReplyFrame:
            return build_reply_frame(
                envelope, bot_key=self.app_id, status=status, body=body, received_at=received_at
            )

        declared = envelope.protocol_version
        if declared is not None and declared > SOCKET_MODE_PROTOCOL_VERSION:
            # A newer protocol may change what a reply means, so it is refused before any work.
            logger.warning(
                "socket-mode: envelope %s declared protocol version %s",
                envelope.envelope_id,
                declared,
            )
            return reply(400, {"error": f"unsupported protocolVersion {declared}"})
        raw = read_envelope_activity(envelope)
        if raw is None:
            logger.warning("socket-mode: envelope %s held no activity", envelope.envelope_id)
            return None
        invoke = is_invoke_envelope(envelope)
        try:
            activity = Activity.model_validate(dict(raw))
        except ValueError:
            logger.warning("socket-mode: envelope %s held no valid activity", envelope.envelope_id)
            return reply(400)
        if not activity.type or not activity.conversation or not activity.conversation.id:
            logger.warning(
                "socket-mode: envelope %s lacked a type or a conversation", envelope.envelope_id
            )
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
            # A close cancels what is still being handled; the stop's log names the message.
            if self.on_cancelled is not None:
                self.on_cancelled(activity.id)
            raise
        except Exception as error:
            logger.warning(
                "socket-mode: turn failed on envelope %s: %s",
                envelope.envelope_id,
                type(error).__name__,
            )
            return reply(500, {"error": "bot handler error"} if invoke else None)

        if activity.id and activity.id not in self._answered:
            self._answered[activity.id] = time.monotonic()
            while len(self._answered) > ANSWERED_KEPT:
                del self._answered[next(iter(self._answered))]
        if invoke:
            return reply(response.status if response else 501, response.body if response else None)
        return reply(200)

    def answered_ago(self, activity_id: str | None) -> float | None:
        """Seconds since this activity's first copy was answered; None while it is being handled.

        The copied connection sends the reply frame as soon as the handler returns, so this is
        when the service was acknowledged, to within the send.
        """
        at = self._answered.get(activity_id or "")
        return None if at is None else time.monotonic() - at

    def idle_seconds(self) -> float:
        """Seconds since a message last arrived on any connection."""
        return time.monotonic() - self._last_arrival
