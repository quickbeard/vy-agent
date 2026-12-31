"""A stand-in for the service Vy's replies go to.

It answers on loopback as the Bot Connector does for a message sent to a conversation, and
records what it was sent, where and over which connection, so that a test can see how many
connections Vy opened. It can also answer with a redirect, or with a failure.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

from aiohttp import web


@dataclass
class ReplyService:
    """What the stand-in saw."""

    port: int = 0
    activities: list[dict[str, Any]] = field(default_factory=list)
    # The path of each request, which names the conversation and, for a reply, the message.
    paths: list[str] = field(default_factory=list)
    authorizations: list[str | None] = field(default_factory=list)
    connections: list[tuple[str, int]] = field(default_factory=list)
    redirect_to: str | None = None
    # A status to answer every request with, in place of taking it.
    fail_with: int | None = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    @property
    def distinct_connections(self) -> int:
        return len(set(self.connections))


@asynccontextmanager
async def serve_replies() -> AsyncIterator[ReplyService]:
    """Serves the reply service on a free loopback port."""
    service = ReplyService()

    async def activities(request: web.Request) -> web.StreamResponse:
        peer = request.transport.get_extra_info("peername") if request.transport else ("?", 0)
        service.connections.append((peer[0], peer[1]))
        service.authorizations.append(request.headers.get("Authorization"))
        if service.redirect_to:
            raise web.HTTPFound(service.redirect_to)
        if service.fail_with is not None:
            return web.json_response({"error": {"code": "MadeUp"}}, status=service.fail_with)
        service.paths.append(request.path)
        service.activities.append(await request.json())
        return web.json_response({"id": f"reply-{len(service.activities)}"})

    app = web.Application()
    app.router.add_post("/v3/conversations/{conversation}/activities", activities)
    app.router.add_post("/v3/conversations/{conversation}/activities/{activity}", activities)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    service.port = runner.addresses[0][1]
    try:
        yield service
    finally:
        await runner.cleanup()
