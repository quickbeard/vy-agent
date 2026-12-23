"""The handover between pods, for the socket-mode spike's probe (research note, stage 2's item 2).

When a pod hands its connections over, another pod opens one connection per region that names the
first pod's as replaced, as Microsoft's transport does within one process when it renews a socket.
The pods share nothing, so the connection IDs go from one to the other through this endpoint: one
JSON line each way over TCP, signed with a key derived from the bot's client secret, inside the
cluster only. It is the spike's shortcut, not a design for Vy, which would use Redis.

Limits, since it is the first inbound listener in a bot whose point is to have none: the test
deployment's network policy admits the bot's own pods only; a request must be signed and recent;
and a pod opens connections on request only while it holds none (see `SocketModeHost.take_over`),
so no caller can push it toward Teams' limit of four connections a region.

Verbs, each answered `{"ok": true}` or `{"ok": false, "reason": ...}`:

    take    {"ids": {region: connection ID}}   open connections naming these; answer once ready
    give    {}                                  hand this pod's connections to the caller
    release {}                                  close this pod's connections, naming none
    rejoin  {}                                  open connections again, naming none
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
        try:
            if verb == "take":
                ids = request.get("ids")
                if not isinstance(ids, dict) or not all(
                    isinstance(key, str) and isinstance(value, str) for key, value in ids.items()
                ):
                    return {"ok": False, "reason": "no connection IDs"}
                named = ",".join(map(short, ids.values()))
                self.record("handover", step=step, role="take", named=named)
                await self.host.take_over(ids)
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
