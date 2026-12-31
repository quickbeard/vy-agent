"""The messaging endpoint, and the HTTPS path as a delivery path (spec 002, FR-001 to FR-003,
FR-037; research.md R3, R8; contracts/http.md).

One route, `POST /api/messages`, and nothing else. Its answers are those of contracts/http.md, and
none carries content from the activity or a reason beyond its status:

- `202`: the activity was acknowledged; what Vy does with it comes after;
- `400`: the body is not an activity, or has no type or conversation;
- `403`: an activity from another tenant, or one that names none;
- `415`: the body is not sent as JSON;
- `421`: in the local mode, a request addressed to a name that is not this machine's own;
- `501`: an invoke, which this feature does not handle.

`415` and `421` are what keeps a page in a developer's browser from the local endpoint. A
page can post `text/plain` to another site without asking it first; JSON it can't, and Teams
sends nothing else. A page whose name is pointed at this machine is its own site and may send
JSON, and the name it was reached by is then still the page's (FR-018).

The path acknowledges first and handles after: `handle` is started as a tracked task once the
answer has been sent, and a handler replies by a send of its own (FR-003).

Not built yet, and phase 4's: the check of Bot Service's token, which comes before the body is
read, with the answers `401` and `413`. Until then this endpoint serves the local mode alone,
unauthenticated and on loopback only (FR-018), and the composition root starts it in no other.
"""

import json
import time
from collections.abc import Callable
from datetime import UTC, datetime
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response
from starlette.background import BackgroundTask
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect

from vy_agent.core.inbound import Admission, Arrival
from vy_agent.core.inflight import InFlight
from vy_agent.core.ports import Counts, Handling, Readiness
from vy_agent.delivery.http.server import Listener
from vy_agent.outbound.reply import ReplyClients
from vy_agent.settings import is_loopback
from vy_agent.teams.inbound import NotAnActivityError, parse
from vy_agent.teams.turn import Teams

ROUTE = "/api/messages"
_PATH = "http"
_REFUSED = frozenset({Admission.OTHER_TENANT, Admission.NO_TENANT})


def _now() -> datetime:
    return datetime.now(UTC)


def _sent_as_json(request: Request) -> bool:
    media_type = request.headers.get("content-type", "").split(";")[0]
    return media_type.strip().lower() == "application/json"


def _to_this_machine(request: Request) -> bool:
    """Whether the request was addressed to this machine by one of its own names."""
    name = request.headers.get("host", "")
    if any(mark in name for mark in "@/?#"):
        return False
    try:
        host = urlsplit(f"//{name}").hostname
    except ValueError:
        return False
    return host is not None and is_loopback(host)


def messaging_app(
    *,
    teams: Teams,
    inflight: InFlight,
    counts: Counts,
    loopback_only: bool,
    clock: Callable[[], float] = time.monotonic,
    now: Callable[[], datetime] = _now,
) -> FastAPI:
    """The messaging application: the one route, and no page that describes it.
    `loopback_only` is the local mode's: a request is then taken only when it was addressed to
    this machine by one of its own names."""
    # No page describes the route, and no address near it is sent on to it.
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)

    @app.exception_handler(HTTPException)
    async def status_alone(request: Request, error: HTTPException) -> Response:
        # Any other route or method: the status, and no body.
        del request
        return Response(status_code=error.status_code, headers=error.headers)

    @app.post(ROUTE)
    async def messages(request: Request) -> Response:
        received_tick, received_at = clock(), now()
        # Both before the body is read, and both a count and a status like any other rejection.
        if loopback_only and not _to_this_machine(request):
            counts.add("rejected", reason="not_an_activity")
            return Response(status_code=421)
        if not _sent_as_json(request):
            counts.add("rejected", reason="not_an_activity")
            return Response(status_code=415)
        try:
            # Not JSON, JSON nested past what Python reads, or JSON that is no activity.
            activity = parse(json.loads(await request.body()))
        except (ValueError, RecursionError, NotAnActivityError, ClientDisconnect):
            # A caller that hangs up before its body is whole sent no activity either. Nobody
            # reads the answer; the count is what is left of it.
            counts.add("rejected", reason="not_an_activity")
            return Response(status_code=400)
        try:
            turn = teams.turn(
                activity,
                arrival=Arrival(path=_PATH),
                received_at=received_at,
                received_tick=received_tick,
            )
        except NotAnActivityError:
            # Refused before `admit`, so before anything was counted or logged for it.
            counts.add("rejected", reason="not_an_activity")
            return Response(status_code=400)
        handle = turn.handle
        if handle is None:
            # An activity from another tenant is refused. Any other is acknowledged, whatever
            # becomes of it (contracts/commands.md).
            return Response(status_code=403 if turn.admission in _REFUSED else 202)

        async def start() -> None:
            inflight.start(turn.activity_id, handle())

        # Acknowledge, then handle: the task is started once the answer has been sent.
        return Response(status_code=501 if turn.invoke else 202, background=BackgroundTask(start))

    return app


class HttpDelivery:
    """The HTTPS path, as the composition root sees a delivery path."""

    def __init__(
        self,
        *,
        host: str,
        port: int,
        clients: ReplyClients,
        app_id: str,
        inflight: InFlight,
        counts: Counts,
        local_mode: bool,
    ) -> None:
        self._host = host
        self._port = port
        self._local_mode = local_mode
        self._clients = clients
        self._app_id = app_id
        self._inflight = inflight
        self._counts = counts
        self._listener: Listener | None = None
        self._role = "starting"

    @property
    def port(self) -> int:
        return self._listener.port if self._listener is not None else self._port

    async def start(self, handling: Handling) -> None:
        """Returns once the endpoint takes activities. Raises CantListenError when its address
        can't be bound."""
        teams = Teams(handling=handling, clients=self._clients, app_id=self._app_id)
        app = messaging_app(
            teams=teams,
            inflight=self._inflight,
            counts=self._counts,
            loopback_only=self._local_mode,
        )
        listener = Listener(app, host=self._host, port=self._port)
        await listener.start()
        self._listener = listener
        self._role = "serving"

    async def stop(self, budget: float) -> None:
        """Stops taking activities. The requests in flight are the stop sequence's to wait for."""
        del budget  # one budget for the whole stop is phase 5's
        self._role = "stopping"
        if self._listener is not None:
            await self._listener.stop()

    def readiness(self) -> Readiness:
        serving = self._role == "serving" and self._listener is not None and self._listener.serving
        return Readiness(ready=serving, states={"delivery": _PATH, "role": self._role})
