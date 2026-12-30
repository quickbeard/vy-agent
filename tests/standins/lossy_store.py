"""A stand-in for a shared store whose connection breaks between a command and its answer.

It speaks enough of Redis's protocol for a claim. Told to, it stores a claim's key and closes the
connection without answering, which is what a failover, a restart or a proxy's reset looks like
to the pod that sent the claim: the key is set, and the pod never hears. A client that sends the
command again finds its own key there. It can also answer late, after the pod has given up.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager


class LossyStore:
    """A store on loopback that keeps claims' keys and can lose an answer."""

    def __init__(self) -> None:
        self.port = 0
        self.keys: set[str] = set()
        self.sets = 0
        self.connections = 0
        self.lose_next_answer = False
        self.close_after_answer = False
        self.delay_next_answer = 0.0
        self._open: set[asyncio.StreamWriter] = set()

    def close_connections(self) -> None:
        """Closes what is still open, so that a test that failed ends and does not wait."""
        for writer in list(self._open):
            writer.close()

    async def _command(self, reader: asyncio.StreamReader) -> list[str] | None:
        header = await reader.readline()
        if not header:
            return None
        words: list[str] = []
        for _ in range(int(header[1:])):
            size = int((await reader.readline())[1:])
            words.append((await reader.readexactly(size + 2))[:-2].decode())
        return words

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections += 1
        self._open.add(writer)
        try:
            while (words := await self._command(reader)) is not None:
                name = words[0].upper()
                if name == "HELLO":
                    writer.write(b"%1\r\n$5\r\nproto\r\n:3\r\n")
                elif name == "SET":
                    self.sets += 1
                    held = words[1] in self.keys
                    self.keys.add(words[1])
                    if self.lose_next_answer:
                        self.lose_next_answer = False
                        return
                    if self.delay_next_answer:
                        delay, self.delay_next_answer = self.delay_next_answer, 0.0
                        await asyncio.sleep(delay)
                    writer.write(b"_\r\n" if held else b"+OK\r\n")
                    if self.close_after_answer:
                        self.close_after_answer = False
                        await writer.drain()
                        return
                else:
                    writer.write(b"+OK\r\n")
                await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            return
        finally:
            self._open.discard(writer)
            writer.close()


@asynccontextmanager
async def serve_lossy_store() -> AsyncIterator[LossyStore]:
    store = LossyStore()
    server = await asyncio.start_server(store.serve, "127.0.0.1", 0)
    store.port = server.sockets[0].getsockname()[1]
    try:
        yield store
    finally:
        server.close()
        store.close_connections()
        await server.wait_closed()
