"""The composition root: one place where Vy's parts are made and joined (spec 002, FR-001,
FR-002; research.md R1).

It builds, in this order: the counts, the store, the registry of commands, the profile's check of
users, the order of checks, the reply clients, and the delivery path that `VY_DELIVERY` names.
Nothing else in Vy builds an adapter, so a test can give the core stand-ins, and a later feature
adds a command by one line here.

What is not built yet is refused, and not left out without a word: Vy with a bot's credentials,
since the checks that guard it against Teams are phase 4 of spec 002; the decline switch, phase
4; socket mode, phase 6. So until phase 4 nothing of Vy can face Teams: it runs in the local
mode alone, unauthenticated and on loopback only (FR-018).
"""

import asyncio
import contextlib
import signal
from typing import Any

from vy_agent.commands import echo
from vy_agent.core.commands import Registry
from vy_agent.core.handling import Handling
from vy_agent.core.inflight import InFlight
from vy_agent.core.ports import SwitchState
from vy_agent.delivery.http.messaging import HttpDelivery
from vy_agent.delivery.http.server import CantListenError
from vy_agent.guards.users import users_for
from vy_agent.observability.counts import Counts
from vy_agent.observability.logging import Arrivals, Events, emit
from vy_agent.outbound.hosts import CallGuard, reply_hosts
from vy_agent.outbound.reply import ReplyClients
from vy_agent.outbound.sign_in import SignIn
from vy_agent.settings import STOP_MARGIN_SECONDS, Settings, in_cluster
from vy_agent.state.fallback import FallbackStore
from vy_agent.state.keys import Keys
from vy_agent.state.local_store import LocalStore
from vy_agent.state.redis_store import RedisStore, connect

STARTING = "starting"
SERVING = "serving"


def not_built_yet(settings: Settings) -> tuple[str, str] | None:
    """The setting that asks for a part of Vy that does not exist yet, with a line that says
    which phase of spec 002 builds it. None when these settings can be served."""
    if settings.delivery == "socket":
        return "VY_DELIVERY", "socket mode is not built yet (spec 002, phase 6)"
    if not settings.local_mode:
        return (
            "VY_CLIENT_ID",
            "Vy does not run with a bot's credentials yet: the checks of the token, the tenant "
            "and the listed conversations are not built (spec 002, phase 4)",
        )
    if settings.decline_file is not None:
        return "VY_DECLINE_FILE", "the decline switch is not built yet (spec 002, phase 4)"
    return None


def refused_here(settings: Settings) -> tuple[str, str] | None:
    """The setting and the line of a refusal to serve where this process runs, or None. With no
    credentials Vy takes activities from anyone who reaches it, so the local mode is for a
    developer's machine and is refused in a cluster (Principle I, FR-018). The fuller
    detection, and a module of its own for the local mode's refusals, are phase 4's."""
    if settings.local_mode and in_cluster():
        return (
            "VY_CLIENT_ID",
            "Vy has no credentials and is in a cluster: the local mode is for a developer's "
            "machine (FR-018)",
        )
    return None


class RefusedHereError(Exception):
    """These settings are not served where this process runs. `setting` names which."""

    def __init__(self, setting: str) -> None:
        super().__init__(setting)
        self.setting = setting


class NotBuiltYetError(Exception):
    """These settings ask for a part of Vy that does not exist yet. `setting` names which."""

    def __init__(self, setting: str) -> None:
        super().__init__(setting)
        self.setting = setting


class _NoSwitch:
    """Development with no decline file: the switch is off, and health says there is none
    (research.md, R11). The switch that reads a file is phase 4's."""

    def state(self) -> SwitchState:
        return SwitchState.NONE

    def declining(self) -> bool:
        return False


class App:
    """Vy, composed from its settings."""

    def __init__(
        self,
        settings: Settings,
        *,
        sign_in: SignIn | None = None,
        shared: RedisStore | None = None,
    ) -> None:
        """Composes Vy. A test may give the two parts that reach outside the process: the
        sign-in, and the shared store."""
        self.settings = settings
        self.counts = Counts()
        events = Events()

        # The store: the shared one where the deployment names one, and the pod's own beside
        # it, which is also the fallback while the shared one is unavailable (FR-010).
        if shared is None and settings.state_url.get_secret_value():
            keys = Keys(settings.state_prefix, settings.client_id)
            shared = RedisStore(connect(settings), keys, ttl_seconds=settings.dedup_ttl_seconds)
        self._shared = shared
        self.local = LocalStore(ttl_seconds=settings.dedup_ttl_seconds)
        self.store = FallbackStore(shared, self.local, counts=self.counts, events=events)

        # The commands. A later feature registers its own here, and touches nothing else. The
        # diagnostic ones do not exist as production (FR-060).
        self.registry = Registry()
        if not settings.production:
            echo.register(self.registry)

        self.handling = Handling(
            store=self.store,
            # The investigator's list, or everyone for the assistant and the local mode.
            users=users_for(settings),
            commands=self.registry,
            counts=self.counts,
            events=events,
            switch=_NoSwitch(),
            # The arrival log exists outside production only, and no setting names it (FR-065).
            arrivals=None if settings.production else Arrivals(),
            handler_seconds=settings.handler_seconds,
        )

        guard = CallGuard(counts=self.counts, events=events)
        if sign_in is None and not settings.local_mode:
            sign_in = SignIn(
                client_id=settings.client_id,
                tenant_id=settings.tenant_id,
                client_secret=settings.client_secret.get_secret_value(),
                guard=guard,
                events=events,
            )
        self.sign_in = sign_in
        self.clients = ReplyClients(
            sign_in=sign_in,
            guard=guard,
            hosts=reply_hosts(settings),
            local_mode=settings.local_mode,
        )

        self.inflight = InFlight()
        # The delivery path `VY_DELIVERY` names. The socket path is phase 6's, and
        # `not_built_yet` refuses it before an App is made.
        self.delivery = HttpDelivery(
            host=settings.http_host,
            port=settings.http_port,
            clients=self.clients,
            app_id=settings.client_id,
            inflight=self.inflight,
            counts=self.counts,
            local_mode=settings.local_mode,
        )
        self._background: list[asyncio.Task[Any]] = []
        self.role = STARTING

    async def start(self) -> None:
        """Starts Vy. Returns once it takes activities. Raises CantListenError when the
        messaging endpoint's address can't be bound."""
        emit("starting", role=self.role)
        loop = asyncio.get_running_loop()
        # The counts' line, at an interval and once more at the stop (R18).
        self._background.append(
            loop.create_task(self.counts.write_every(self.settings.counts_seconds))
        )
        # Each token is renewed ahead of its expiry, so that no request waits on the sign-in
        # service (R5). The first token is fetched before Vy listens: phase 5.
        if self.sign_in is not None:
            self._background.append(loop.create_task(self.sign_in.keep_fresh()))
        await self.delivery.start(self.handling)
        self.role = SERVING
        emit("started", role=self.role)

    async def stop(self) -> None:
        """Stops Vy: no new activity, the requests in flight finished or logged by ID
        (FR-026), then the background work and the connections. The handler from the process's
        first line and the one budget for all of it are phase 5's."""
        role = self.role
        emit("stopping", role=role)
        await self.delivery.stop(self._budget)
        for entry in await self.inflight.wait(self._budget):
            emit("unfinished", level="warning", activity=entry.activity_id)
        await self.inflight.end()
        for task in self._background:
            task.cancel()
        for task in self._background:
            # The counts' task writes its last line on the way out.
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._background.clear()
        await self.clients.close()
        if self._shared is not None:
            await self._shared.close()
        emit("stopped", role=role)

    @property
    def _budget(self) -> float:
        return max(self.settings.grace_seconds - STOP_MARGIN_SECONDS, 0.0)


async def serve(settings: Settings, *, stop: asyncio.Event | None = None) -> None:
    """Runs Vy until it is told to stop: by SIGTERM or Ctrl+C, or by `stop` where a caller
    gives one. Raises CantListenError when the messaging endpoint's address can't be bound,
    RefusedHereError for the local mode in a cluster, and NotBuiltYetError for settings Vy
    can't serve yet: the two refusals are made here as well as by the entry point, so that
    neither rests on one caller."""
    refused = refused_here(settings)
    if refused is not None:
        raise RefusedHereError(refused[0])
    missing = not_built_yet(settings)
    if missing is not None:
        raise NotBuiltYetError(missing[0])
    told = stop or asyncio.Event()
    if stop is None:
        loop = asyncio.get_running_loop()
        for number in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(number, told.set)
            except NotImplementedError:  # Windows has no signal handlers on the loop
                signal.signal(number, lambda *_: loop.call_soon_threadsafe(told.set))
    app = App(settings)
    try:
        try:
            await app.start()
        except CantListenError:
            emit("refused_to_start", level="error", setting="VY_HTTP_PORT")
            raise
        await told.wait()
    finally:
        await app.stop()
