"""The handover between pods, for the socket-mode spike (research note, stage 2's item 2).

When a pod hands its connections over, another pod opens one connection per region that names the
first pod's as replaced, as Microsoft's transport does within one process when it renews a socket.
The pods share nothing, so the connection IDs go from one to the other through this endpoint: one
JSON line each way over TCP, signed with a key derived from the bot's client secret, inside the
cluster only. It is the spike's shortcut, not a design for Vy, which would use Redis.

Two things use it. The probe (`podswap`) hands the connections between two pods at a command.
The handover on a stop does it when Kubernetes stops a pod: a new pod that finds another pod
holding connections stands by, holding none (`PodHandover.stand_by`), and a pod told to stop
hands its connections to a pod that holds none, then closes them once they are quiet
(`PodHandover.stop`). The research note states its rules ("The handover on a pod's stop").

Limits, since it is the first inbound listener in a bot whose point is to have none: the test
deployment's network policy admits the bot's own pods only; a request must be signed and recent;
and a pod opens connections on request only while it holds none (see `SocketModeHost.take_over`)
and isn't stopping, so no caller can push it toward Teams' limit of four connections a region.

Verbs, each answered `{"ok": true}` or `{"ok": false, "reason": ...}`:

    take    {"ids": {region: connection ID}}   open connections naming these; answer once ready
                                                (and "seconds": how long the connecting may take)
    give    {}                                  hand this pod's connections to the caller
    release {}                                  close this pod's connections, naming none
    rejoin  {}                                  open connections again, naming none
    status  {}                                  also answers "holding" and "stopping", yes or no
"""

import asyncio
import contextlib
import hashlib
import hmac
import json
import socket
import time
from collections.abc import Awaitable, Callable

from agents_host import DEFAULT_HANDOFF, HandoverError, SocketModeHost

PORT = 8790
MAX_LINE = 16 * 1024
FRESH_SECONDS = 30.0  # a request older or newer than this is refused
READ_SECONDS = 5.0  # how long a caller has to send its line
# The handover on a stop (the research note's three rules, and the wait for quiet of item 2).
TAKER_SECONDS = 15.0  # how long a stopping pod looks for a pod that holds no connections
ASK_SECONDS = 1.0  # how often it asks, and how long a pod has to answer `status`
TAKE_SECONDS = 15.0  # how long the taker has to connect
STANDBY_SECONDS = 90.0  # how long a new pod waits to be handed connections
QUIET_SECONDS = 5.0  # with no message for this long, handed-over connections are closed
MOST_SECONDS = 20.0  # and after this long whatever arrives

Handler = Callable[[str, dict[str, object], str], Awaitable[dict[str, object]]]
Record = Callable[..., None]


def key_from(secret: str) -> bytes:
    """A key for this endpoint alone, so the client secret itself is never what signs."""
    return hashlib.sha256(b"vy-spike-handover\n" + secret.encode()).digest()


def _signature(key: bytes, body: bytes) -> str:
    return hmac.new(key, body, hashlib.sha256).hexdigest()


def encode(key: bytes, verb: str, **fields: object) -> bytes:
    body = json.dumps({"verb": verb, "at": time.time(), **fields}, separators=(",", ":")).encode()
    return _signature(key, body).encode() + b" " + body + b"\n"


def decode(key: bytes, line: bytes, *, now: float | None = None) -> dict[str, object]:
    """The request in a signed line, or ValueError if it isn't signed, well formed and recent."""
    signature, _, body = line.strip().partition(b" ")
    if not hmac.compare_digest(signature.decode(errors="replace"), _signature(key, body)):
        raise ValueError("bad signature")
    request = json.loads(body)
    if not isinstance(request, dict) or not isinstance(request.get("verb"), str):
        raise ValueError("not a request")
    at = request.get("at")
    if not isinstance(at, (int, float)) or abs((now or time.time()) - at) > FRESH_SECONDS:
        raise ValueError("stale")
    return request


async def serve(key: bytes, handler: Handler, *, host: str = "0.0.0.0", port: int = PORT):  # noqa: S104 - any of the pod's addresses; the network policy limits callers
    """Answers signed requests with `handler(verb, request, caller's address)`."""

    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        caller = (writer.get_extra_info("peername") or ("?",))[0]
        try:
            try:
                async with asyncio.timeout(READ_SECONDS):
                    line = await reader.readuntil(b"\n")
                request = decode(key, line)
            except (
                TimeoutError,
                ValueError,
                asyncio.IncompleteReadError,
                asyncio.LimitOverrunError,
            ):
                reply: dict[str, object] = {"ok": False, "reason": "refused"}
            else:
                reply = await handler(str(request["verb"]), request, caller)
            # A caller that has gone, such as a readiness probe that only opens the port.
            with contextlib.suppress(OSError):
                writer.write(json.dumps(reply).encode() + b"\n")
                await writer.drain()
        finally:
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()

    return await asyncio.start_server(answer, host, port, limit=MAX_LINE)


async def call(
    key: bytes, address: str, verb: str, *, port: int = PORT, within: float = 60.0, **fields: object
) -> dict[str, object]:
    """Sends one signed request to a pod and returns its answer."""
    async with asyncio.timeout(within):
        reader, writer = await asyncio.open_connection(address, port, limit=MAX_LINE)
        try:
            writer.write(encode(key, verb, **fields))
            await writer.drain()
            answer = json.loads(await reader.readuntil(b"\n"))
        finally:
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()
    return answer if isinstance(answer, dict) else {"ok": False, "reason": "bad answer"}


async def peers(name: str, *, port: int = PORT) -> list[str]:
    """The other pods' addresses: the test deployment's headless Service lists every pod's."""
    own: set[str] = set()
    with contextlib.suppress(OSError):
        own = {str(info[4][0]) for info in socket.getaddrinfo(socket.gethostname(), None)}
    found = await asyncio.get_running_loop().getaddrinfo(name, port, type=socket.SOCK_STREAM)
    return sorted({str(info[4][0]) for info in found} - own)


def short(connection_id: str) -> str:
    """A connection ID's short digest, to match one pod's log line with another's."""
    return hashlib.sha256(connection_id.encode()).hexdigest()[:8]


def _reason(error: Exception) -> str:
    return str(error) if isinstance(error, HandoverError) else type(error).__name__


class PodHandover:
    """One pod's side of the handover: answers the other pod, and runs the probe."""

    def __init__(
        self, host: SocketModeHost, key: bytes, record: Record, *, peer_port: int = PORT
    ) -> None:
        self.host, self.key, self.record, self.peer_port = host, key, record, peer_port
        self.stopping = False  # set once the pod is told to stop: it then takes nothing over
        self._taken = asyncio.Event()  # set when this pod has taken connections over

    async def ask(self, peer: str, verb: str, within: float = 60.0, **fields: object) -> None:
        answer = await call(self.key, peer, verb, port=self.peer_port, within=within, **fields)
        if not answer.get("ok"):
            raise HandoverError(f"the other pod: {answer.get('reason')}")

    async def hand_over(self, peer: str, step: object) -> None:
        """Hands this pod's connections to `peer` by name, then closes them as a renewal does."""
        if not self.host.holding:
            raise HandoverError("parked")
        ids = self.host.transport.connection_ids()
        self.record("handover", step=step, role="give", named=",".join(map(short, ids.values())))
        started = time.monotonic()
        await self.ask(peer, "take", ids=ids, step=step)
        taken = time.monotonic() - started
        drained = await self.host.park(handoff=DEFAULT_HANDOFF)
        self.record(
            "handover",
            step=step,
            role="closed",
            taken_s=round(taken, 2),
            drained_s=round(drained, 2),
        )

    async def answer(self, verb: str, request: dict[str, object], caller: str) -> dict[str, object]:
        """Answers the other pod's requests (the verbs above)."""
        step = request.get("step")
        started = time.monotonic()
        if verb == "status":  # asked about once a second by a stopping pod: no log line
            return {"ok": True, "holding": self.host.holding, "stopping": self.stopping}
        try:
            if verb == "take":
                ids = request.get("ids")
                if not isinstance(ids, dict) or not all(
                    isinstance(key, str) and isinstance(value, str) for key, value in ids.items()
                ):
                    return {"ok": False, "reason": "no connection IDs"}
                named = ",".join(map(short, ids.values()))
                self.record("handover", step=step, role="take", named=named)
                if self.stopping:
                    raise HandoverError("stopping")
                seconds = request.get("seconds")  # how long the caller gives the connecting
                within = float(seconds) if isinstance(seconds, (int, float)) else 45.0
                await self.host.take_over(ids, within=min(max(within, 1.0), 45.0))
                self._taken.set()
            elif verb == "give":
                await self.hand_over(caller, step)
            elif verb == "release":
                await self.host.park(handoff=DEFAULT_HANDOFF)
            elif verb == "rejoin":
                await self.host.rejoin()
            else:
                return {"ok": False, "reason": "unknown verb"}
        except (HandoverError, OSError, TimeoutError, ValueError) as error:
            self.record("handover", step=step, role=verb, refused=_reason(error))
            return {"ok": False, "reason": _reason(error)}
        done = {"take": "ready", "give": "given", "release": "released", "rejoin": "rejoined"}
        seconds = round(time.monotonic() - started, 2)
        self.record("handover", step=step, role=done[verb], seconds=seconds)
        return {"ok": True}

    async def find(self, name: str) -> list[str]:
        """The other pods' addresses."""
        return await peers(name, port=self.peer_port)

    async def others(self, name: str) -> list[dict[str, object]]:
        """Every other pod that answers `status`: its address and what it said."""

        async def state(peer: str) -> dict[str, object] | None:
            try:
                answer = await call(
                    self.key, peer, "status", port=self.peer_port, within=ASK_SECONDS
                )
            except (OSError, EOFError, TimeoutError, ValueError):
                return None  # not listening yet, or gone
            return {**answer, "peer": peer} if answer.get("ok") else None

        try:
            found = await self.find(name)
        except OSError:
            return []
        return [answer for answer in await asyncio.gather(*map(state, found)) if answer]

    async def stand_by(self, seconds: float = STANDBY_SECONDS) -> None:
        """A pod that started holding nothing waits to be handed connections (rule 2).

        After `seconds` with none handed over, it connects by itself, naming none.
        """
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(seconds):
                await self._taken.wait()
        while not self._taken.is_set() and not self.stopping:
            if self.host.holding:  # a takeover is connecting: if it fails, the pod is parked again
                await asyncio.sleep(ASK_SECONDS)
                continue
            started = time.monotonic()
            await self.host.rejoin()
            took = round(time.monotonic() - started, 2)
            self.record("handover", role="standby", phase="connected alone", seconds=took)
            return

    async def stop(self, name: str, *, budget: float) -> None:
        """A pod told to stop hands its connections to a pod that holds none (rule 1).

        It looks for one for TAKER_SECONDS, handling messages meanwhile. With a taker, it waits
        for its connections to go quiet and closes them, and so it does when a takeover failed;
        with none, it returns holding them, and the caller closes them as before. `budget` is
        how long the whole stop may take.
        """
        self.stopping = True
        if not self.host.holding:
            return
        started = time.monotonic()

        def left() -> float:
            return budget - (time.monotonic() - started)

        ids = self.host.transport.connection_ids()
        self.record("handover", step="stop", role="give", named=",".join(map(short, ids.values())))
        # A pod that refuses before it connects (it holds connections, or is stopping) is passed
        # over. One that fails while connecting, or whose answer is lost, ends the search: what
        # became of the named connections is then unknown. The taker may have named them and
        # Teams moved its routing, so the pod waits for quiet as after a takeover. If the name
        # didn't take, messages keep arriving, and the wait ends at its limit in the old close.
        taker, failed = None, False
        while (
            taker is None and not failed and time.monotonic() - started < min(TAKER_SECONDS, budget)
        ):
            for other in await self.others(name):
                if other.get("holding") or other.get("stopping"):
                    continue
                seconds = min(TAKE_SECONDS, max(left() - 2.0, 1.0))
                # Read again just before they are named: the search can last TAKER_SECONDS, and
                # the pod's own transport goes on renewing its sockets meanwhile.
                ids = self.host.transport.connection_ids()
                try:
                    await self.ask(
                        str(other["peer"]),
                        "take",
                        seconds + 2.0,
                        ids=ids,
                        step="stop",
                        seconds=seconds,
                    )
                except (HandoverError, OSError, EOFError, TimeoutError, ValueError) as error:
                    reason = _reason(error)
                    self.record("handover", step="stop", role="give", refused=reason)
                    failed = not reason.endswith(("holding connections", "stopping"))
                    if failed:
                        break
                    continue
                taker = other["peer"]
                break
            else:
                await asyncio.sleep(ASK_SECONDS)
        taken = round(time.monotonic() - started, 2)
        if taker is None and not failed:
            self.record("handover", step="stop", role="alone", waited_s=taken)
            return
        # A stopping pod doesn't hold back its own renewals. One that falls between the naming
        # and the close leaves a connection that no pod named: the line says so.
        renewed = self.host.transport.connection_ids() != ids

        def before_close() -> None:
            nonlocal renewed
            renewed = renewed or self.host.transport.connection_ids() != ids

        quiet, forced = await self.host.park_when_quiet(
            quiet=QUIET_SECONDS,
            most=min(MOST_SECONDS, max(left() - 1.0, 0.0)),
            before_close=before_close,
        )
        self.record(
            "handover",
            step="stop",
            role="closed" if taker is not None else "failed",
            taken_s=taken,
            quiet_s=round(quiet, 2),
            forced=forced,
            renewed=renewed,
        )

    async def probe(self, peer: str, count: int, period: float) -> None:
        """Hands the connections between this pod and `peer` `count` times, `period` s apart.

        The other pod first closes its connections, naming none: a setup step, not counted. At
        the end both connect again as before, the parked one naming nothing.
        """
        self.record("handover", role="probe", phase="start", count=count, period=period)
        try:
            await self.ask(peer, "release", step=0)
            for step in range(1, count + 1):
                await asyncio.sleep(period)
                if self.host.holding:
                    await self.hand_over(peer, step)
                else:
                    await self.ask(peer, "give", within=120.0, step=step)
        except (HandoverError, OSError, TimeoutError, ValueError) as error:
            self.record("handover", role="probe", phase="stopped", reason=_reason(error))
        finally:
            try:
                if self.host.holding:
                    await self.ask(peer, "rejoin", step="end")
                else:
                    await self.host.rejoin()
            finally:
                self.record("handover", role="probe", phase="off")
