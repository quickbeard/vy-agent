"""Runs the stage-2 bot's logic with made-up envelopes, a local stand-in for Teams' reply service,
and faked tokens and Graph calls. Nothing leaves the machine.

uv run --project agents agents_offline_test.py
"""

import asyncio
import contextlib
import dataclasses
import itertools
import json
import logging
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

os.environ |= {
    "CLIENT_ID": "00000000-0000-0000-0000-00000000000a",
    "CLIENT_SECRET": "not-a-secret",
    "TENANT_ID": "tenant-a",
    "TEST_CONVERSATIONS": "19:listed@thread.v2",
    "SPIKE_MARKER": "zebra-marker",
}

import agents_bot as bot
import agents_host
import handover
import httpx2
from aiohttp import web
from microsoft_agents.authentication.msal import MsalAuth
from microsoft_agents.hosting.core.security import OutboundHostValidator
from socket_mode.negotiate import NegotiateError
from socket_mode.signalr import SignalRProtocolError
from socket_mode.types import (
    SocketActivityEnvelope,
    SocketConnectionHandlers,
    SocketModeCallbacks,
    SocketReadyFrame,
)

bot.RESULTS = Path(tempfile.mkdtemp()) / "events.jsonl"
bot.SLOW_SECONDS = 0
bot.EDIT_SECONDS = 0
refuse_edits = False
replies: list[tuple[str, str, dict[str, object]]] = []
graph_calls: list[str] = []


class LocalOnly:
    """Stands in for the SDK's host validator, which accepts only HTTPS: allows the local server."""

    enabled = True

    def __init__(self, prefix: str) -> None:
        self.prefix = prefix

    def is_allowed(self, url: str) -> bool:
        return url.startswith(self.prefix)


async def reply_service(request: web.Request) -> web.Response:
    body = await request.json() if request.can_read_body else {}
    replies.append((request.method, request.path_qs, body))
    if request.method == "PUT" and refuse_edits:
        return web.json_response({"error": {"code": "BadArgument"}}, status=400)
    return web.json_response({"id": f"sent-{len(replies)}"})


def marked_row_region_free(rows: list[dict[str, object]]) -> bool:
    return all(row.get("region") is None for row in rows if row.get("id") == "13")


class FakeRegion:
    """Stands in for one region's socket, as the transport passes it to dispatch."""

    geo = "apac"

    def can_dispatch(self, generation: int) -> bool:
        return generation == 0


async def fake_token(*_: object, **__: object) -> str:
    return "fake-token"


async def fake_send(
    _: httpx2.AsyncClient, request: httpx2.Request, **__: object
) -> httpx2.Response:
    url = str(request.url)
    if "graph.microsoft.com" in url:
        graph_calls.append(url)
        return httpx2.Response(
            200,
            json={"value": [{"id": "1"}, {"visibleHistoryStartDateTime": "x"}]},
            request=request,
        )
    # Vy's own edit or delete of a private message, made to the reply service's address.
    parts = urlsplit(url)
    body = json.loads(request.content) if request.content else {}
    replies.append((request.method, f"{parts.path}?{parts.query}", body))
    if refuse_edits and request.method == "PUT":
        return httpx2.Response(400, json={"error": {"code": "BadArgument"}}, request=request)
    return httpx2.Response(200, json={"id": "changed"}, request=request)


def envelope(number: int, payload: dict[str, object]) -> SocketActivityEnvelope:
    return SocketActivityEnvelope(
        envelope_id=str(number),
        type="activity",
        ack_required=True,
        deadline_ms=25_000,
        payload=payload,
    )


def message(
    number: int,
    text: str,
    service: str,
    *,
    mention: bool = True,
    chat: str = "19:listed@thread.v2",
    tenant: str = "tenant-a",
) -> SocketActivityEnvelope:
    me = {"id": f"28:{os.environ['CLIENT_ID']}", "name": "bot"}
    entities = [{"type": "mention", "text": "<at>bot</at>", "mentioned": me}] if mention else []
    return envelope(
        number,
        {
            "type": "message",
            "id": str(number),
            "timestamp": datetime.now(UTC).isoformat(),
            "channelId": "msteams",
            "serviceUrl": service,
            "text": f"<at>bot</at> {text}" if mention else text,
            "entities": entities,
            "from": {"id": "29:user", "name": "Tester"},
            "recipient": me,
            "conversation": {
                "id": chat,
                "conversationType": "groupChat",
                "tenantId": tenant,
                "isGroup": True,
            },
            "channelData": {"tenant": {"id": tenant}},
        },
    )


async def deliver(
    item: SocketActivityEnvelope, status: int = 200
) -> list[tuple[str, str, dict[str, object]]]:
    replies.clear()
    frame = await bot.host.handle_envelope(item)
    await asyncio.sleep(0.1)
    assert frame is not None and frame.status == status, frame
    return list(replies)


class FakeConnection:
    """Stands in for one socket: ready at once, and it notes what the transport does with it."""

    made: list["FakeConnection"] = []  # noqa: RUF012  # shared on purpose: every connection made
    refuse = (
        False  # whether the next connection's negotiate is refused, as an unknown name might be
    )

    def __init__(
        self,
        url: str,
        handlers: SocketConnectionHandlers,
        hook: Callable[[httpx2.Request], Awaitable[None]] | None = None,
    ) -> None:
        self.url, self.handlers, self.hook = url, handlers, hook
        self.owner: object = None  # the host whose transport made it, where a test says
        self.connection_id = f"conn-{len(FakeConnection.made) + 1}"
        self.named: str | None = None  # the connection the transport said this one replaces
        self.ready_at: float | None = None
        self.stopped_at: float | None = None
        self.expires_in_seconds = 600.0
        self.token_expires_at: float | None = None
        self.is_token_expired = False
        FakeConnection.made.append(self)

    @property
    def is_open(self) -> bool:
        return self.ready_at is not None and self.stopped_at is None

    async def start(self, _stop_event: asyncio.Event | None = None) -> None:
        replaced = self.handlers.get_connection_id_to_replace
        self.named = replaced() if replaced is not None else None
        if self.hook is not None:
            # The service negotiate call as the transport sends it, through the host's hook.
            headers = {agents_host.REPLACES_HEADER: self.named} if self.named else {}
            request = httpx2.Request("POST", self.url, headers=headers)
            await self.hook(request)
            self.named = request.headers.get(agents_host.REPLACES_HEADER)
        if FakeConnection.refuse:
            FakeConnection.refuse = False
            raise NegotiateError("refused", None, terminal=True, status_code=403)
        self.token_expires_at = time.monotonic() + self.expires_in_seconds
        self.ready_at = time.monotonic()
        self.handlers.on_ready(SocketReadyFrame(connection_id=self.connection_id))

    async def stop(self) -> None:
        if self.stopped_at is None:
            self.stopped_at = time.monotonic()

    async def wait_for_drain(self, not_before: float) -> None:
        await asyncio.sleep(max(not_before - time.monotonic(), 0))

    def _handle_hub_message(self, message: object, *, received_at: float | None = None) -> None:
        """Where the copied connection passes every frame; the host watches it."""


async def renewals(count: int, limit: float) -> list[FakeConnection]:
    """Waits until `count` more connections have been made, and returns them."""
    start, deadline = len(FakeConnection.made), time.monotonic() + limit
    while len(FakeConnection.made) < start + count:
        assert time.monotonic() < deadline, f"no renewal within {limit} s"
        await asyncio.sleep(0.01)
    return FakeConnection.made[start : start + count]


async def swap_checks(service: str) -> None:
    """The handover experiment: how often sockets are renewed, and what each renewal does."""
    host = bot.host
    default_handoff = agents_host.DEFAULT_HANDOFF

    # The renewal margin: the transport's own unless the experiment sets a period.
    assert host.transport.token_refresh_margin == 60, host.transport.token_refresh_margin
    host.set_swap("replace", period=10.0, name_replaced=True, handoff=default_handoff)
    assert host.transport.token_refresh_margin == 590, host.transport.token_refresh_margin

    # The negotiate hooks: the name of the replaced connection stays or goes, and the token's
    # lifetime is learned from the service's answer.
    request = httpx2.Request(
        "POST", "https://apac.example.test/negotiate", headers={agents_host.REPLACES_HEADER: "old"}
    )
    await host._before_negotiate(request)
    assert request.headers.get(agents_host.REPLACES_HEADER) == "old", request.headers
    host.set_swap("plain", period=10.0, name_replaced=False, handoff=default_handoff)
    await host._before_negotiate(request)
    assert agents_host.REPLACES_HEADER not in request.headers, request.headers
    answer = httpx2.Response(200, json={"url": "x", "expiresIn": 480}, request=request)
    await host._after_negotiate(answer)
    assert host.swap.token_lifetime == 480 and host.transport.token_refresh_margin == 470
    refused = httpx2.Response(429, headers={"Retry-After": "7"}, request=request)
    await host._after_negotiate(refused)  # logged, and the lifetime is left alone
    assert host.swap.token_lifetime == 480, host.swap
    host.swap.token_lifetime = 600.0
    host.set_swap("abrupt", period=10.0, name_replaced=False, handoff=0.0)
    assert agents_host.geo_socket_module.CONNECTION_HANDOFF_SECONDS == 0.0
    host.set_swap("-", period=None, name_replaced=True, handoff=default_handoff)
    assert default_handoff == agents_host.geo_socket_module.CONNECTION_HANDOFF_SECONDS

    # The command: its reply, the phase length it asks for, and the phases in order.
    asked: list[float] = []

    async def note_only(phase_seconds: float) -> None:
        asked.append(phase_seconds)

    run_phases, bot.swap_test = bot.swap_test, note_only
    sent = await deliver(message(19, "swaptest 0.5", service))
    bot.swap_test = run_phases
    assert asked == [30.0] and "3 phases of 0.5 min" in str(sent[0][2]["text"]), (asked, sent)
    bot.SWAP_START_SECONDS = 0
    await bot.swap_test(0.05)
    host._restarting = (
        False  # nothing was serving: the restart only closed sockets that weren't open
    )
    phases = [
        (row["phase"], row.get("named"), row.get("handoff"))
        for row in map(json.loads, bot.RESULTS.read_text().splitlines())
        if row["event"] == "swap phase"
    ]
    assert phases == [
        ("replace", True, default_handoff),
        ("plain", False, default_handoff),
        ("abrupt", False, 0.0),
        ("off", None, None),
    ], phases
    assert host.swap.period is None and host.swap.name_replaced is True, host.swap
    assert default_handoff == agents_host.geo_socket_module.CONNECTION_HANDOFF_SECONDS

    # A second host on fake sockets, to see the copied transport renew them as asked.
    ready: list[int | None] = []
    second = agents_host.SocketModeHost(
        app_id=os.environ["CLIENT_ID"],
        connections=bot.connections,
        on_turn=bot.on_turn,
        host_validator=OutboundHostValidator(["example.test"], enabled=True),
        callbacks=SocketModeCallbacks(
            on_ready=lambda geo, _frame: ready.append(second.transport.generation_of(geo))
        ),
        geos=("apac",),
    )
    second.adapter._host_validator = LocalOnly(service)  # type: ignore[assignment]
    second.transport._connection_factory = FakeConnection  # type: ignore[assignment]
    serving = asyncio.create_task(second.serve())
    first = (await renewals(1, 2.0))[0]
    await asyncio.sleep(1.5)
    assert FakeConnection.made == [first] and ready == [1], (
        "a socket was renewed with no experiment"
    )

    # On: every second (the transport's shortest), the old socket open 0.3 s more.
    second.set_swap("replace", period=1.0, name_replaced=True, handoff=0.3)
    await second.restart()
    opened = await renewals(3, 5.0)
    assert first.stopped_at is not None and opened[0].named is None, "the restart kept a socket"
    assert [later.named for later in opened[1:]] == [c.connection_id for c in opened[:2]], opened
    assert ready[-3:] == [1, 2, 3], ready
    # A message that still comes through the replaced socket is handled, and logged with its
    # generation; then the replaced socket is closed after the handoff time.
    frame = await opened[1].handlers.on_activity(message(20, "ping", service))
    assert frame is not None and frame.status == 200, frame
    await asyncio.sleep(0.45)
    for old, new in itertools.pairwise(opened):
        assert old.stopped_at is not None and new.ready_at is not None, (old, new)
        assert 0.25 <= old.stopped_at - new.ready_at <= 0.6, old.stopped_at - new.ready_at

    # Abrupt: the old socket is closed as soon as the new one is ready.
    second.set_swap("abrupt", period=1.0, name_replaced=False, handoff=0.0)
    await renewals(1, 2.5)  # scheduled before the change
    old, new = FakeConnection.made[-1], (await renewals(1, 2.5))[0]
    await asyncio.sleep(0.1)
    assert old.stopped_at is not None and new.ready_at is not None
    assert old.stopped_at - new.ready_at <= 0.15, old.stopped_at - new.ready_at

    # Off: the renewal already scheduled still happens, up to a second late (the transport adds
    # a random wait before each reconnect), and then no more.
    second.set_swap("-", period=None, name_replaced=True, handoff=default_handoff)
    await asyncio.sleep(2.3)
    count = len(FakeConnection.made)
    await asyncio.sleep(1.6)
    assert len(FakeConnection.made) == count, "sockets were still renewed after the experiment"
    serving.cancel()
    await asyncio.gather(serving, return_exceptions=True)
    assert FakeConnection.made[-1].stopped_at is not None, "a socket was left open"
    row = next(
        row
        for row in map(json.loads, bot.RESULTS.read_text().splitlines())
        if row["event"] == "message" and row["id"] == "20"
    )
    assert row["gen"] == 2 and row["region"] == "apac", row


def fake_host(
    service: str, geos: tuple[str, ...], callbacks: SocketModeCallbacks | None = None
) -> agents_host.SocketModeHost:
    """A host on fake sockets whose negotiate calls go through its own hooks."""
    host = agents_host.SocketModeHost(
        app_id=os.environ["CLIENT_ID"],
        connections=bot.connections,
        on_turn=bot.on_turn,
        host_validator=OutboundHostValidator(["example.test"], enabled=True),
        callbacks=callbacks,
        geos=geos,
    )
    host.adapter._host_validator = LocalOnly(service)  # type: ignore[assignment]

    def made(url: str, handlers: SocketConnectionHandlers) -> FakeConnection:
        connection = FakeConnection(url, handlers, host._before_negotiate)
        connection.owner = host
        return connection

    host.transport._connection_factory = made  # type: ignore[assignment]
    return host


def open_of(host: agents_host.SocketModeHost) -> dict[str, FakeConnection]:
    """A host's open connections, by region."""
    return {
        str(urlsplit(c.url).hostname).split(".")[0]: c
        for c in FakeConnection.made
        if c.owner is host and c.is_open
    }


async def handover_checks(service: str) -> None:
    """The probe of a handover between pods: the endpoint, and two hosts handing over by name."""
    # Signed lines: a changed line, another key and an old line are refused.
    key = handover.key_from("not-a-secret")
    line = handover.encode(key, "take", ids={"apac": "c1"}, step=1)
    assert handover.decode(key, line)["ids"] == {"apac": "c1"}
    for bad, now in (
        (line.replace(b"c1", b"c2"), None),
        (handover.encode(handover.key_from("another"), "take"), None),
        (line, time.time() + handover.FRESH_SECONDS + 1),
    ):
        try:
            handover.decode(key, bad, now=now)
        except ValueError:
            continue
        raise AssertionError(f"accepted: {bad!r}")

    # The hook names a replaced connection only on a takeover's service negotiate call, in the
    # region it was handed, and leaves the SignalR calls after it alone.
    first = fake_host(service, ("apac",))
    first._replacing = {"apac": "theirs"}
    for url, expected in (
        ("https://apac.botapi.skype.com/socketmode/negotiate", "theirs"),
        ("https://emea.botapi.skype.com/socketmode/negotiate", None),
        ("https://apac.signalr.example.test/client/negotiate", None),
    ):
        request = httpx2.Request("POST", url)
        await first._before_negotiate(request)
        assert request.headers.get(agents_host.REPLACES_HEADER) == expected, (url, request.headers)
    first._replacing = {}

    # Two pods, each with its endpoint on this machine. The wait before a handed-over connection
    # closes is shortened from 5 s.
    handover.DEFAULT_HANDOFF = 0.3
    events: list[dict[str, object]] = []

    def note(event: str, **details: object) -> None:
        events.append({"event": event, **details})

    regions = ("apac", "emea")
    one, two = fake_host(service, regions), fake_host(service, regions)
    serving = [asyncio.create_task(host.serve()) for host in (one, two)]
    await renewals(4, 2.0)
    servers = []
    for host in (one, two):
        servers.append(
            await handover.serve(
                key, lambda *a, h=host: sides[h].answer(*a), host="127.0.0.1", port=0
            )
        )
    ports = [server.sockets[0].getsockname()[1] for server in servers]
    sides = {
        one: handover.PodHandover(one, key, note, peer_port=ports[1]),
        two: handover.PodHandover(two, key, note, peer_port=ports[0]),
    }

    # A pod that holds connections refuses to take more, and an unsigned request is refused.
    answer = await handover.call(key, "127.0.0.1", "take", port=ports[0], ids={"apac": "x"})
    assert answer == {"ok": False, "reason": "holding connections"}, answer
    reader, writer = await asyncio.open_connection("127.0.0.1", ports[0])
    writer.write(b'0000 {"verb":"release"}\n')
    await writer.drain()
    assert json.loads(await reader.readline()) == {"ok": False, "reason": "refused"}
    writer.close()
    assert len(open_of(one)) == 2 and one.holding, "a refused request changed something"

    # A parked pod's connections go on handling until the wait ends, then close; while they do,
    # the pod still counts as holding them and refuses to take more.
    parking = asyncio.create_task(two.park(handoff=0.3))
    await asyncio.sleep(0.1)
    frame = await open_of(two)["apac"].handlers.on_activity(message(21, "ping", service))
    assert frame is not None and frame.status == 200, frame
    answer = await handover.call(key, "127.0.0.1", "take", port=ports[1], ids={"apac": "x"})
    assert answer == {"ok": False, "reason": "holding connections"}, answer
    assert await parking >= 0.3 and not open_of(two) and not two.holding
    await asyncio.sleep(0.3)
    assert not open_of(two), "a parked pod connected again"
    await two.rejoin()
    assert len(open_of(two)) == 2 and two.holding

    # The probe: three handovers, each naming the other pod's connections, then both rejoin.
    before = len(FakeConnection.made)
    await sides[one].probe("127.0.0.1", 3, 0.05)
    made = FakeConnection.made[before:]
    giver_of = {}
    for connection in made:
        if connection.named:
            giver_of[connection] = next(
                c for c in FakeConnection.made if c.connection_id == connection.named
            )
    handed = list(giver_of.items())
    assert len(handed) == 6, [(c.connection_id, c.named) for c in made]
    for new, old in handed:
        assert new.owner is not old.owner and new.url == old.url, (new.url, old.url)
        assert new.ready_at is not None and old.stopped_at is not None
        assert old.stopped_at - new.ready_at >= 0.3, old.stopped_at - new.ready_at
    owners = [new.owner for new, _ in handed[::2]]
    # The other pod is parked first, so the first handover goes to it.
    assert owners == [two, one, two], "the connections didn't go back and forth"
    unnamed = [c for c in made if not c.named]
    assert len(unnamed) == 2 and {c.owner for c in unnamed} == {one}, unnamed  # the rejoin
    assert len(open_of(one)) == 2 and len(open_of(two)) == 2, "both pods should hold connections"
    roles = [(e.get("step"), e["role"]) for e in events if e["event"] == "handover"]
    assert roles[:2] == [(None, "take")] * 2, roles  # the refused take, logged as such
    roles = roles[roles.index((None, "probe")) :]
    assert roles[-1] == (None, "probe") and (0, "released") in roles, roles
    assert [r for r in roles if r[1] in ("ready", "closed")] == [
        (1, "ready"),
        (1, "closed"),
        (2, "ready"),
        (2, "closed"),
        (3, "ready"),
        (3, "closed"),
    ], roles

    # A takeover whose negotiate is refused leaves the giver holding and the taker parked.
    await two.park(handoff=0.0)
    FakeConnection.refuse = True
    try:
        await sides[one].hand_over("127.0.0.1", 9)
    except agents_host.HandoverError as error:
        assert "NegotiateError" in str(error), error
    else:
        raise AssertionError("a refused takeover was taken for a handover")
    assert len(open_of(one)) == 2 and one.holding and not two.holding and not open_of(two)
    await two.rejoin()
    assert len(open_of(two)) == 2

    for server in servers:
        server.close()
    for task in serving:
        task.cancel()
    await asyncio.gather(*serving, return_exceptions=True)
    assert "not-a-secret" not in json.dumps(events)


async def stop_checks(service: str) -> None:
    """The handover on a pod's stop: a pod standing by takes a stopping pod's connections."""
    key = handover.key_from("not-a-secret")
    handover.QUIET_SECONDS, handover.MOST_SECONDS = 0.3, 2.0
    handover.TAKER_SECONDS, handover.ASK_SECONDS = 0.6, 0.1
    events: list[dict[str, object]] = []

    def note(event: str, **details: object) -> None:
        events.append({"event": event, **details})

    def roles() -> list[object]:
        return [e.get("role") for e in events if e["event"] == "handover" and e.get("step")]

    # Four pods on one machine: each endpoint on its own loopback address, all on one port.
    regions = ("apac", "emea")
    hosts = [fake_host(service, regions) for _ in range(4)]
    one, two, three, four = hosts
    addresses = {host: f"127.0.0.{index}" for index, host in enumerate(hosts, start=2)}
    sides: dict[agents_host.SocketModeHost, handover.PodHandover] = {}
    servers = [
        await handover.serve(key, lambda *a: sides[one].answer(*a), host=addresses[one], port=0)
    ]
    port = servers[0].sockets[0].getsockname()[1]
    for host in hosts[1:]:
        servers.append(
            await handover.serve(
                key, lambda *a, h=host: sides[h].answer(*a), host=addresses[host], port=port
            )
        )
    running = {one, two, three}

    for host in hosts:
        side = handover.PodHandover(host, key, note, peer_port=port)

        async def find(_name: str, me: agents_host.SocketModeHost = host) -> list[str]:
            return [addresses[other] for other in hosts if other is not me and other in running]

        side.find = find  # type: ignore[method-assign]
        sides[host] = side

    # Two pods hold connections; the third starts while they do, so it stands by, holding none.
    serving = {host: asyncio.create_task(host.serve()) for host in (one, two)}
    await renewals(4, 2.0)
    others = await sides[three].others("pods")
    assert [other["holding"] for other in others] == [True, True], others
    three.start_parked()
    serving[three] = asyncio.create_task(three.serve())
    standing_by = asyncio.create_task(sides[three].stand_by(5.0))
    await asyncio.sleep(0.05)
    assert not three.holding and not open_of(three)
    answer = await handover.call(key, addresses[three], "status", port=port)
    assert answer == {"ok": True, "holding": False, "stopping": False}, answer

    # The first pod is told to stop: the pod standing by opens connections that name its own,
    # and it closes only once nothing has arrived for the quiet time.
    old = open_of(one)
    stopping = asyncio.create_task(sides[one].stop("pods", budget=10.0))
    new = await renewals(2, 2.0)
    assert {c.named for c in new} == {c.connection_id for c in old.values()}, new
    assert all(c.owner is three for c in new) and len(open_of(one)) == 2
    await asyncio.sleep(0.15)
    arrived = time.monotonic()
    frame = await old["apac"].handlers.on_activity(message(31, "hello", service, mention=False))
    assert frame is not None and frame.status == 200, frame
    await stopping
    closed = [c.stopped_at for c in old.values()]
    assert all(at is not None and at - arrived >= 0.3 for at in closed), "closed before quiet"
    assert not one.holding and sides[one].stopping and len(open_of(three)) == 2
    assert roles() == ["give", "take", "ready", "closed"], roles()
    assert events[-1]["forced"] is False and events[-1]["quiet_s"] >= 0.45, events[-1]
    await standing_by  # handed connections, so it never connected by itself
    assert len([c for c in FakeConnection.made if c.owner is three]) == 2
    # A stopping pod takes nothing over, though it holds none.
    answer = await handover.call(key, addresses[one], "take", port=port, ids={"apac": "x"})
    assert answer == {"ok": False, "reason": "stopping"}, answer
    serving.pop(one).cancel()
    running.discard(one)

    # With no pod standing by, a stopping pod waits its time for a taker, then returns still
    # holding its connections, which its caller closes as before.
    events.clear()
    started = time.monotonic()
    await sides[two].stop("pods", budget=10.0)
    assert time.monotonic() - started >= 0.6 and len(open_of(two)) == 2 and two.holding
    assert roles() == ["give", "alone"], roles()
    sides[two].stopping = False

    # A takeover that fails ends the search. What became of the named connections is unknown,
    # so the stopping pod waits for quiet as after a takeover, then closes; the line says failed.
    events.clear()
    four.start_parked()
    serving[four] = asyncio.create_task(four.serve())
    running.add(four)
    await asyncio.sleep(0.05)
    FakeConnection.refuse = True
    await sides[two].stop("pods", budget=10.0)
    refusals = [str(e["refused"]) for e in events if e.get("refused")]
    assert len(refusals) == 2 and all("NegotiateError" in r for r in refusals), events
    assert roles()[-1] == "failed" and not four.holding and not open_of(two), (roles(), events)
    last = events[-1]
    assert last["taken_s"] < 0.3 and last["quiet_s"] >= 0.3 and last["forced"] is False, last
    assert last["renewed"] is False, last
    sides[two].stopping = False
    await two.rejoin()

    # A socket renewed between the naming and the close is told: the taker named the old one.
    events.clear()
    renewing = open_of(two)["apac"]
    stopping_two = asyncio.create_task(sides[two].stop("pods", budget=10.0))
    await asyncio.sleep(0.15)  # named by now; the wait for quiet lasts 0.3 s
    assert four.holding and len(open_of(two)) == 2, "not yet handed over, or closed too soon"
    renewing.connection_id = "renewed-meanwhile"
    await stopping_two
    assert roles()[-1] == "closed" and events[-1]["renewed"] is True, events[-1]
    sides[two].stopping = False
    await four.park(handoff=0.0)
    sides[four]._taken.clear()  # as a pod that was never handed any
    await two.rejoin()

    # Connections that never go quiet are closed at the limit, and the close is called forced;
    # a message still being handled holds the close back the same way.
    async def keep_arriving(connection: FakeConnection) -> None:
        for number in itertools.count(40):
            await connection.handlers.on_activity(message(number, "x", service, mention=False))
            await asyncio.sleep(0.1)

    busy = asyncio.create_task(keep_arriving(open_of(two)["apac"]))
    waited, forced = await two.park_when_quiet(quiet=0.3, most=0.8)
    busy.cancel()
    assert forced and 0.8 <= waited < 1.2 and not open_of(two), (waited, forced)
    await two.rejoin()
    in_flight = open_of(two)["emea"]
    in_flight._inflight = {object(): 0.0}  # type: ignore[attr-defined]
    parking = asyncio.create_task(two.park_when_quiet(quiet=0.1, most=5.0))
    await asyncio.sleep(0.5)
    assert not parking.done() and len(open_of(two)) == 2, "closed with a message in flight"
    in_flight._inflight = {}  # type: ignore[attr-defined]
    waited, forced = await parking
    assert not forced and 0.5 <= waited < 1.0, (waited, forced)

    # A pod that stands by and is handed nothing connects by itself, naming none.
    events.clear()
    before = len(FakeConnection.made)
    await sides[four].stand_by(0.2)
    made = FakeConnection.made[before:]
    assert len(made) == 2 and not any(c.named for c in made) and four.holding, made
    assert events[-1]["phase"] == "connected alone", events

    # The bot's own start: with no pod holding connections it connects at once; with one, it
    # starts parked. And its stop ends the serving whatever the handover did.
    bot.HANDOVER_PEERS = "pods"
    try:
        answers: list[dict[str, object]] = []

        async def fake_others(_name: str) -> list[dict[str, object]]:
            return answers

        bot.pod_handover.others = fake_others  # type: ignore[method-assign]
        await bot.start_holding_or_standing_by()
        assert bot.host._may_connect.is_set(), "a first pod stood by"
        answers.append({"ok": True, "holding": True, "stopping": False, "peer": "x"})
        await bot.start_holding_or_standing_by()
        assert not bot.host._may_connect.is_set(), "a pod connected though another holds"
        for task in list(bot.background):
            task.cancel()
        bot.host._may_connect.set()

        async def fail(*_: object, **__: object) -> None:
            raise OSError("no pods")

        bot.pod_handover.stop = fail  # type: ignore[method-assign]
        forever = asyncio.create_task(asyncio.sleep(60))
        await bot.stop_orderly(forever)
        await asyncio.sleep(0)
        assert forever.cancelled(), "the stop left the bot serving"
    finally:
        bot.HANDOVER_PEERS = ""
        bot.pod_handover.stopping = False

    for server in servers:
        server.close()
    for task in serving.values():
        task.cancel()
    await asyncio.gather(*serving.values(), return_exceptions=True)
    assert "not-a-secret" not in json.dumps(events)


async def watch_checks(service: str) -> None:
    """How a socket was lost, the silences on a connection, and the count of its frames."""
    lost: list[dict[str, object]] = []
    logging.getLogger("socket_mode").setLevel(logging.CRITICAL)  # its warning of the loss below
    host = fake_host(
        service,
        ("apac",),
        SocketModeCallbacks(
            on_disconnected=lambda geo, error, _terminal: lost.append(
                {"region": geo, **host.transport.ended(error)}
            )
        ),
    )
    serving = asyncio.create_task(host.serve())
    try:
        deadline = time.monotonic() + 5
        while "apac" not in open_of(host):
            assert time.monotonic() < deadline, "the fake socket never opened"
            await asyncio.sleep(0.01)
        connection = open_of(host)["apac"]
        ping = {"type": 6}
        connection._handle_hub_message(ping)
        await asyncio.sleep(0.05)
        connection._handle_hub_message(ping)
        await asyncio.sleep(0.2)
        connection._handle_hub_message(ping)
        counted = host.transport.frame_stats()
        assert list(counted) == ["apac"], counted
        connections, frames, longest = counted["apac"]
        assert (connections, frames) == (1, 3) and 0.19 < longest < 0.5, counted
        assert host.transport.frame_stats()["apac"] == (1, 0, 0.0), "a count wasn't started again"

        # A silence: the transport's timeout ends the connection, and the line says so.
        options = host.transport._options
        host.transport._options = dataclasses.replace(options, server_timeout=0.6)
        await asyncio.sleep(0.2)
        silence = TimeoutError()
        connection.handlers.on_closed(silence)
        deadline = time.monotonic() + 5
        while not lost:
            assert time.monotonic() < deadline, "a lost socket wasn't reported"
            await asyncio.sleep(0.01)
        assert lost[0]["region"] == "apac" and lost[0]["cause"] == "silence", lost
        assert lost[0]["error"] == "TimeoutError" and lost[0]["code"] is None, lost
        assert isinstance(lost[0]["silent_s"], float) and 0.1 <= lost[0]["silent_s"] < 1, lost
    finally:
        serving.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await serving

    # A close, by the service's own message or by the socket, is known at once. No text is kept.
    said = SignalRProtocolError("marker-text")
    assert host.transport.ended(said) == {
        "cause": "closed",
        "error": "SignalRProtocolError",
        "code": None,
    }

    class CutError(Exception):
        rcvd = type("Close", (), {"code": 1006})()

    cut = host.transport.ended(CutError("marker-text"))
    assert cut == {"cause": "closed", "error": "CutError", "code": 1006}, cut
    assert host.transport.ended(None)["cause"] == "unknown"
    # A timeout that no silence of the server timeout came before, as while connecting.
    assert host.transport.ended(TimeoutError())["cause"] == "timeout"
    host.transport._options = dataclasses.replace(options, server_timeout=30.0)
    assert host.transport.ended(silence)["cause"] == "timeout", "0.2 s passed for a silence"

    # The copied connection itself, never started: a ping through it is counted as a frame.
    host.transport._connection_factory = None
    real = host.transport.create_connection(
        "https://apac.example.test/negotiate",
        SocketConnectionHandlers(
            on_activity=host.handle_envelope, on_ready=lambda _frame: None, on_closed=lost.append
        ),
    )
    assert type(real).__name__ == "SignalRSocketConnection", type(real)
    host.transport.frame_stats()
    real._handle_hub_message({"type": 6})  # type: ignore[attr-defined]
    real._handle_hub_message({"type": 6})  # type: ignore[attr-defined]
    assert sum(frames for _, frames, _ in host.transport.frame_stats().values()) == 2
    assert host.transport.ended(ValueError("marker-text"))["cause"] == "error"


async def arrival_checks(service: str) -> None:
    """Where a missing message went: a line for each connection made, for each activity frame as
    it arrives, for each activity the transport refuses, for the transport's own warnings, and
    for the first token.
    """
    connecting: list[dict[str, object]] = []
    arrived: list[dict[str, object]] = []
    refused: list[dict[str, object]] = []
    warned: list[str] = []

    class Warned(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            warned.append(record.getMessage())

    listening = Warned()
    logging.getLogger("agents_host").addHandler(listening)
    host = fake_host(service, ("apac",))
    host.transport.on_connecting = lambda **seen: connecting.append(seen)
    host.transport.on_arrival = lambda **seen: arrived.append(seen)
    host.transport.on_refused = lambda **seen: refused.append(seen)
    serving = asyncio.create_task(host.serve())
    try:
        deadline = time.monotonic() + 5
        while "apac" not in open_of(host):
            assert time.monotonic() < deadline, "the fake socket never opened"
            await asyncio.sleep(0.01)
        connection = open_of(host)["apac"]
        assert connecting == [{"region": "apac", "renewal": False}], connecting

        # An activity frame is told as it arrives, in either spelling, with no content; a ping
        # is not. Before the ready frame it is told too, and says so.
        frame = {
            "type": 1,
            "target": "Activity",
            "arguments": [
                {"EnvelopeId": "e-1", "Payload": {"type": "message", "id": "77", "text": "zz"}}
            ],
        }
        connection._handle_hub_message(frame)
        connection._handle_hub_message({"type": 6})
        ready = asyncio.get_running_loop().create_future()
        ready.set_result(None)
        connection._ready = ready  # type: ignore[attr-defined]  # as the copied connection has it
        late = {"envelopeId": "e-2", "activity": {"type": "invoke", "id": 5}}
        connection._handle_hub_message({"type": 1, "target": "activity", "arguments": [late]})
        connection._handle_hub_message({"type": 1, "target": "activity", "arguments": "odd"})
        connection._handle_hub_message({"type": 1, "target": "SocketReady", "arguments": [{}]})
        assert arrived == [
            {
                "envelope": "e-1",
                "activity": "77",
                "kind": "message",
                "region": "apac",
                "ready": False,
            },
            {
                "envelope": "e-2",
                "activity": None,
                "kind": "invoke",
                "region": "apac",
                "ready": True,
            },
            {"envelope": None, "activity": None, "kind": None, "region": "apac", "ready": True},
        ], arrived

        # What the copied transport refuses without a line gets one: an activity from a
        # connection that isn't the region's serving one. One from the serving connection gets
        # none, and here it holds no activity, which the host now says.
        region = host.transport._geos[0]  # type: ignore[attr-defined]
        serving_now = host.transport.generation_of("apac")
        assert await host.transport.dispatch(region, 99, envelope(50, {})) is None
        assert refused == [
            {
                "envelope": "50",
                "region": "apac",
                "gen": 99,
                "serving": serving_now,
                "accepting": True,
            }
        ], refused
        assert serving_now is not None
        assert await host.transport.dispatch(region, serving_now, envelope(51, {})) is None
        assert len(refused) == 1, refused
        assert warned == ["socket-mode: envelope 51 held no activity"], warned
    finally:
        logging.getLogger("agents_host").removeHandler(listening)
        serving.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await serving

    def rows(event: str) -> list[dict[str, object]]:
        lines = map(json.loads, bot.RESULTS.read_text().splitlines())
        return [row for row in lines if row["event"] == event]

    # The copied transport's warnings: its fixed words and the error's type, and no more.
    transport_log = logging.getLogger("socket_mode")
    level, propagate = transport_log.level, transport_log.propagate
    bot.log_transport_warnings()
    bot.log_transport_warnings()  # twice adds one handler
    try:
        logging.getLogger("socket_mode.connection").warning(
            "Socket Mode activity handler raised %s",
            "marker-text",
            exc_info=ValueError("marker-text"),
        )
        logging.getLogger("socket_mode.connection").info("not a warning")
    finally:
        transport_log.setLevel(level)
        transport_log.propagate = propagate
    told = rows("transport warning")
    assert len(told) == 1, told
    assert told[0]["source"] == "socket_mode.connection" and told[0]["error"] == "ValueError", told
    assert told[0]["what"] == "Socket Mode activity handler raised %s", told

    # The first token, fetched before the pod listens: how long it took, and a failure's type.
    await bot.fetch_first_token()

    async def failing() -> str:
        raise ConnectionError("marker-text")

    bot.host.bot_token = failing  # type: ignore[method-assign]
    try:
        await bot.fetch_first_token()
    finally:
        del bot.host.bot_token
    first, second = rows("first token")
    assert first["error"] is None and 0 <= first["seconds"] < 5, first  # type: ignore[operator]
    assert second["error"] == "ConnectionError", second


def stops_on_sigterm(module: str, first_slow_import: str) -> None:
    """A bot told to stop while still starting exits at once and cleanly.

    The signal comes as the bot reaches its first slow import, so the test passes only if the
    handler is installed before it: then the process exits with 0, where the default would end it
    with -15 and an import that finished would exit with 3.
    """
    code = (
        "import importlib.abc, os, signal, sys\n"
        "class AtTheFirstSlowImport(importlib.abc.MetaPathFinder):\n"
        "    def find_spec(self, name, path, target=None):\n"
        f"        if name == {first_slow_import!r}:\n"
        "            os.kill(os.getpid(), signal.SIGTERM)\n"
        "sys.meta_path.insert(0, AtTheFirstSlowImport())\n"
        f"import {module}\n"
        "sys.exit(3)  # the import finished: the signal came too early for the handler\n"
    )
    # Runs this interpreter with fixed code: no outside input reaches the command.
    stopping = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code],
        cwd=Path(__file__).parent,
        env=os.environ,
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert stopping.returncode == 0, f"a starting bot ignored SIGTERM: {stopping.returncode}"
    assert b"event=stopped phase=starting" in stopping.stdout, stopping.stdout


async def main() -> None:
    server = web.Application()
    server.router.add_route("*", "/{tail:.*}", reply_service)
    runner = web.AppRunner(server)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = runner.addresses[0][1]
    service = f"http://127.0.0.1:{port}/apac/"

    MsalAuth.get_access_token = fake_token  # type: ignore[method-assign]
    httpx2.AsyncClient.send = fake_send  # type: ignore[method-assign]
    bot.REPLY_SCHEME, bot.REPLY_HOSTS = "http", {"127.0.0.1"}
    bot.host.adapter._host_validator = LocalOnly(service)  # type: ignore[assignment]

    sent = await deliver(message(1, "ping", service))
    assert len(sent) == 1 and sent[0][2]["text"] == "pong", sent
    assert "/v3/conversations/" in sent[0][1] and "isTargetedActivity" not in sent[0][1], sent
    assert await deliver(message(1, "ping", service)) == [], "a duplicate was answered"
    # Each copy's line names its envelope, and the second says how long ago the first was answered.
    first, second = (
        row
        for row in map(json.loads, bot.RESULTS.read_text().splitlines())
        if row["event"] == "message" and row["id"] == "1"
    )
    assert first["envelope"] == "1" and "first_done_s" not in first, first
    assert second["duplicate"] is True and second["envelope"] == "1", second
    assert 0 <= second["first_done_s"] < 5, second

    sent = await deliver(message(2, "private", service))
    assert len(sent) == 1 and "isTargetedActivity=true" in sent[0][1], sent
    assert sent[0][2]["text"] == "Only you can see this.", sent

    sent = await deliver(message(3, "slow", service))
    await asyncio.sleep(0.3)
    texts = [reply[2].get("text") for reply in replies]
    assert texts == ["Working on it…", "Done after 0 s."], texts

    sent = await deliver(message(4, "read", service))
    assert len(graph_calls) == 2 and "HTTP 200, 2 read" in str(sent[0][2]["text"]), (
        graph_calls,
        sent,
    )

    assert await deliver(message(5, "marker-text", service, mention=False)) == [], (
        "answered without a mention"
    )
    assert await deliver(message(6, "ping", service, chat="19:other@thread.v2")) == [], (
        "answered in an unlisted chat"
    )
    assert await deliver(message(7, "ping", service, tenant="tenant-b")) == [], (
        "answered another tenant"
    )
    assert await deliver(message(8, "ping", "https://evil.example.com/"), status=403) == [], (
        "a token could go to an unknown host"
    )

    quoted = message(9, "ping", service)
    assert isinstance(quoted.payload, dict)
    quoted.payload["entities"] += [
        {"type": "clientInfo", "locale": "vi-VN", "timezone": "Asia/Saigon"},
        {
            "type": "quotedReply",
            "quotedReply": {
                "messageId": "8",
                "senderName": "Quoted Person",
                "preview": "quoted-marker",
            },
        },
    ]
    quoted.payload["attachments"] = [{"contentType": "text/html", "content": "quoted-marker"}]
    await deliver(quoted)

    base = {
        "channelId": "msteams",
        "serviceUrl": service,
        "from": {"id": "29:user", "name": "Tester"},
    }
    me = {"id": f"28:{os.environ['CLIENT_ID']}"}
    personal = {"id": "a:personal", "conversationType": "personal", "tenantId": "tenant-a"}
    await deliver(
        envelope(
            10,
            {
                **base,
                "type": "installationUpdate",
                "id": "10",
                "action": "add",
                "recipient": me,
                "conversation": personal,
            },
        )
    )
    group = {"id": "19:listed@thread.v2", "conversationType": "groupChat", "tenantId": "tenant-a"}
    await deliver(
        envelope(
            11,
            {
                **base,
                "type": "conversationUpdate",
                "id": "11",
                "recipient": me,
                "conversation": group,
                "membersAdded": [me],
            },
        )
    )

    # The region whose socket delivered a message, through the transport's own dispatch.
    replies.clear()
    # In its own task, as the transport runs each envelope, so the region stays with this message.
    frame = await asyncio.create_task(
        bot.host.transport.dispatch(FakeRegion(), 0, message(12, "ping", service))  # type: ignore[arg-type]
    )
    assert frame is not None and frame.status == 200, frame

    # The marker word: where another person's words travel, as yes or no.
    marked = message(13, "ping zebra-marker", service)
    assert isinstance(marked.payload, dict)
    marked.payload["entities"] += [
        {
            "type": "quotedReply",
            "quotedReply": {"messageId": "8", "preview": "a zebra-marker quote"},
        }
    ]
    marked.payload["attachments"] = [
        {
            "contentType": "text/html",
            "content": '<blockquote itemtype="x"><p>zebra-marker</p></blockquote><p>ping</p>',
        }
    ]
    await deliver(marked)

    # The private placeholder, replaced by the answer; then Teams refusing the edit.
    global refuse_edits
    await deliver(message(14, "edit", service))
    await asyncio.sleep(0.3)
    assert [reply[0] for reply in replies] == ["POST", "PUT"], replies
    assert "isTargetedActivity=true" in replies[0][1], replies
    # The edit: the targeted flag, the placeholder's ID, and no recipient in the body.
    assert replies[1][1].endswith("/activities/sent-1?isTargetedActivity=true"), replies
    assert "recipient" not in replies[1][2] and replies[1][2]["text"].startswith("Done"), replies
    refuse_edits = True
    await deliver(message(15, "edit", service))
    await asyncio.sleep(0.3)
    assert [reply[0] for reply in replies] == ["POST", "PUT", "POST", "DELETE"], replies
    assert "isTargetedActivity=true" in replies[2][1], replies
    assert replies[3][1].endswith("/activities/sent-1?isTargetedActivity=true"), replies
    refuse_edits = False

    # A private message deleted on its own, with the targeted flag.
    await deliver(message(16, "remove", service))
    await asyncio.sleep(0.3)
    assert [reply[0] for reply in replies] == ["POST", "DELETE"], replies
    assert replies[1][1].endswith("/activities/sent-1?isTargetedActivity=true"), replies

    # An edit without the targeted flag: the private send has the flag, the edit has no query
    # at all and no recipient, and nothing follows it, whether Teams accepts it or refuses it.
    for number in (17, 18):
        refuse_edits = number == 18
        await deliver(message(number, "unflagged", service))
        await asyncio.sleep(0.3)
        assert [reply[0] for reply in replies] == ["POST", "PUT"], replies
        assert "isTargetedActivity=true" in replies[0][1], replies
        assert replies[1][1].endswith("/activities/sent-1?"), replies
        assert "isTargetedActivity" not in replies[1][1], replies
        assert "recipient" not in replies[1][2] and replies[1][2]["type"] == "message", replies
    refuse_edits = False

    await swap_checks(service)
    await handover_checks(service)
    await stop_checks(service)
    await watch_checks(service)
    await arrival_checks(service)

    log = bot.RESULTS.read_text()
    rows = [json.loads(line) for line in log.splitlines()]
    shaped = next(row for row in rows if row["event"] == "message" and row["id"] == "9")
    assert shaped["entities"] == "clientInfo,mention,quotedReply" and shaped["mentions"] == 1, (
        shaped
    )
    assert shaped["attachments"] == "text/html" and shaped["time_zone"] is True, shaped
    assert {"action": "add", "kind": "personal"}.items() <= next(
        row for row in rows if row["event"] == "install"
    ).items()
    members = next(row for row in rows if row["event"] == "members")
    assert members["added"] == 1 and members["bot_added"] is True, members
    region = next(row for row in rows if row["event"] == "message" and row["id"] == "12")
    assert region["region"] == "apac" and shaped["region"] is None, (region, shaped)
    assert region["gen"] == 0 and shaped["gen"] is None, (region, shaped)
    assert marked_row_region_free(rows), "a region leaked into a later message"
    marked_row = next(row for row in rows if row["event"] == "message" and row["id"] == "13")
    assert marked_row["marker_text"] and marked_row["marker_html"] and marked_row["marker_quote"], (
        marked_row
    )
    assert marked_row["html_names"] == "@itemtype,blockquote,p", marked_row
    assert shaped["marker_text"] is False and shaped["marker_html"] is False, shaped
    graph = next(row for row in rows if row["event"] == "graph")
    assert graph["with_history"] == 1, graph
    assert all("seconds" in row for row in rows if row["event"] == "replied"), rows
    edits = [row for row in rows if row["event"].startswith("edit")]
    assert [(row["event"], row.get("updated"), row.get("deleted")) for row in edits] == [
        ("edit", True, None),
        ("edit", False, None),
        ("edit fallback", None, True),
    ], edits
    assert edits[1]["status"] == 400 and edits[1]["code"] == "BadArgument", edits
    removed = next(row for row in rows if row["event"] == "remove")
    assert removed["deleted"] is True and removed["status"] == 200, removed
    sends = [row for row in rows if row["event"] == "private sent"]
    assert [row["has_id"] for row in sends] == [True] * 5, sends
    unflagged = [row for row in rows if row["event"] == "unflagged edit"]
    assert [(row["updated"], row["status"], row["code"]) for row in unflagged] == [
        (True, 200, None),
        (False, 400, "BadArgument"),
    ], unflagged
    ping = next(row for row in rows if row["event"] == "message" and row["id"] == "1")
    assert (ping["mention_at"], ping["word_at"], ping["word_is_tag"]) == (0, 13, False), ping
    assert ping["text_tags"] == "at", ping
    for secret in (
        "marker-text",
        "Tester",
        "quoted-marker",
        "Quoted Person",
        "Asia/Saigon",
        "not-a-secret",
        "zebra-marker",
    ):
        assert secret not in log, f"content, a name, a time zone or a secret was logged: {secret}"
    await runner.cleanup()
    print("All checks passed.")


stops_on_sigterm("agents_bot", "certifi")
asyncio.run(main())
