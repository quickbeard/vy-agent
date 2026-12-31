"""uvicorn, embedded: Vy creates each server and owns the process's signals (spec 002,
research.md R8, R17).

As shipped, uvicorn's server installs its own handlers for SIGINT and SIGTERM while it serves, and
puts the old ones back when it ends. Vy stops in one sequence of its own, with one budget, so the
server here installs none: it overrides the one public method uvicorn has for them (fact 7 of
research.md), and is stopped by the stop sequence and by nothing else.

Vy binds the socket itself and hands it to uvicorn. An address that can't be bound is then an
error Vy sees and names, where uvicorn's own answer to it is to end the process.
"""

import asyncio
import contextlib
import socket
from collections.abc import Generator
from typing import Any

import uvicorn

# How long a listener that is stopping waits for the requests it is answering.
STOP_SECONDS = 5.0


class CantListenError(Exception):
    """A listener's address could not be bound. It is a type of its own because OSError is a
    wide class, a connection that fails included, and only this is a refusal to start that
    names the port."""


class _Server(uvicorn.Server):
    """uvicorn's server, with no signal handlers of its own."""

    @contextlib.contextmanager
    def capture_signals(self) -> Generator[None, None, None]:
        yield


def _bind(host: str, port: int) -> socket.socket:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    return socket.create_server((host.strip("[]"), port), family=family)


class Listener:
    """One ASGI application on one address. Each of Vy's listeners is its own, on its own
    port, so that a deployment exposes one without the other (FR-038)."""

    def __init__(self, app: Any, *, host: str, port: int) -> None:
        self._app = app
        self._host = host
        self._port = port
        self._server: _Server | None = None
        self._serving: asyncio.Task[None] | None = None

    @property
    def port(self) -> int:
        """The port it listens on: the one it was given, or the one it got for port 0."""
        return self._port

    @property
    def serving(self) -> bool:
        return self._server is not None and self._server.started and not self._server.should_exit

    async def start(self) -> None:
        """Binds and serves. Returns once the listener accepts connections. Raises
        CantListenError when the address can't be bound."""
        try:
            listening = _bind(self._host, self._port)
        except OSError as error:
            raise CantListenError from error
        self._port = listening.getsockname()[1]
        config = uvicorn.Config(
            self._app,
            # The log is Vy's own: uvicorn configures none, and writes no line for a request.
            log_config=None,
            access_log=False,
            lifespan="off",
            server_header=False,
            # What a proxy says of the caller is not believed.
            proxy_headers=False,
            timeout_graceful_shutdown=round(STOP_SECONDS),
        )
        self._server = _Server(config)
        self._serving = asyncio.get_running_loop().create_task(
            self._server.serve(sockets=[listening])
        )
        while not self._server.started:
            if self._serving.done():
                listening.close()
                self._serving.result()  # raises what ended it
                raise OSError("the listener ended before it started")
            await asyncio.sleep(0.005)

    async def stop(self) -> None:
        """Stops accepting, lets the requests it is answering finish, and returns."""
        if self._server is None or self._serving is None:
            return
        self._server.should_exit = True
        with contextlib.suppress(asyncio.CancelledError):
            await self._serving
        self._server = None
        self._serving = None
