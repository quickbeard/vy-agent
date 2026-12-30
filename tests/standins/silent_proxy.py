"""A stand-in for a network that drops an idle connection without telling either side.

It passes bytes between a client and a server on loopback. Told to, it stops passing bytes on the
connections it has, and closes nothing: the client's next request is written and never answered,
which is what a firewall's silent drop looks like from inside (research note, finding 1). New
connections still pass. It needs no special rights, so it runs natively on every platform.
"""

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager


class SilentProxy:
    """A proxy on loopback in front of one server."""

    def __init__(self, upstream_port: int) -> None:
        self._upstream_port = upstream_port
        self.port = 0
        self.accepted = 0
        self._silenced: set[int] = set()
        self._open: dict[int, list[asyncio.StreamWriter]] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    def silence_existing(self) -> None:
        """Every connection open now goes silent. Connections made later pass as before."""
        self._silenced |= set(self._open)

    async def _pump(
        self, number: int, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        with contextlib.suppress(OSError, asyncio.IncompleteReadError):
            while chunk := await reader.read(65536):
                if number in self._silenced:
                    await asyncio.Event().wait()  # holds the bytes, and the connection, for good
                writer.write(chunk)
                await writer.drain()
        if number not in self._silenced:
            with contextlib.suppress(OSError):
                writer.close()

    async def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.accepted += 1
        number = self.accepted
        try:
            up_reader, up_writer = await asyncio.open_connection("127.0.0.1", self._upstream_port)
        except OSError:
            writer.close()
            return
        self._open[number] = [writer, up_writer]
        for task in (
            asyncio.create_task(self._pump(number, reader, up_writer)),
            asyncio.create_task(self._pump(number, up_reader, writer)),
        ):
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        for writers in self._open.values():
            for writer in writers:
                with contextlib.suppress(OSError):
                    writer.close()
        await asyncio.gather(*self._tasks, return_exceptions=True)


@asynccontextmanager
async def serve_proxy(upstream_port: int) -> AsyncIterator[SilentProxy]:
    """Serves the proxy on a free loopback port."""
    proxy = SilentProxy(upstream_port)
    server = await asyncio.start_server(proxy._accept, "127.0.0.1", 0)  # pyright: ignore[reportPrivateUsage]  # the proxy's own server
    proxy.port = server.sockets[0].getsockname()[1]
    try:
        yield proxy
    finally:
        server.close()
        await proxy.close()
        await server.wait_closed()
