"""uvicorn embedded, without its own signal handlers (R8, R17; fact 7 of research.md)."""

import signal
import socket

import httpx
import pytest
from fastapi import FastAPI, Response

from vy_agent.delivery.http.server import CantListenError, Listener


def _app() -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/made-up")
    async def made_up() -> Response:
        return Response(status_code=204)

    return app


async def _status(port: int) -> int:
    async with httpx.AsyncClient(trust_env=False) as client:
        return (await client.get(f"http://127.0.0.1:{port}/made-up")).status_code


async def test_a_listener_serves_on_the_port_it_was_given_until_it_is_stopped() -> None:
    listener = Listener(_app(), host="127.0.0.1", port=0)
    assert not listener.serving
    await listener.start()
    assert listener.serving
    assert listener.port != 0
    assert await _status(listener.port) == 204
    await listener.stop()
    assert not listener.serving
    with pytest.raises(httpx.ConnectError):
        await _status(listener.port)


async def test_the_server_installs_no_signal_handler_of_its_own() -> None:
    # Fact 7. uvicorn's own server replaces the handlers of SIGINT and SIGTERM while it serves.
    # Vy owns the process's signals, so that one stop sequence runs, with one budget (R17).
    def vys_own(number: int, frame: object) -> None:
        raise AssertionError("no signal is sent in this test")

    before = {number: signal.signal(number, vys_own) for number in (signal.SIGINT, signal.SIGTERM)}
    try:
        listener = Listener(_app(), host="127.0.0.1", port=0)
        await listener.start()
        assert signal.getsignal(signal.SIGINT) is vys_own
        assert signal.getsignal(signal.SIGTERM) is vys_own
        assert await _status(listener.port) == 204
        await listener.stop()
        assert signal.getsignal(signal.SIGINT) is vys_own
        assert signal.getsignal(signal.SIGTERM) is vys_own
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


async def test_an_address_that_can_not_be_bound_is_an_error_vy_sees() -> None:
    # uvicorn's own answer to it is to end the process.
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        listener = Listener(_app(), host="127.0.0.1", port=taken.getsockname()[1])
        with pytest.raises(CantListenError):
            await listener.start()
        assert not listener.serving
        await listener.stop()


async def test_stopping_a_listener_that_never_started_does_nothing() -> None:
    await Listener(_app(), host="127.0.0.1", port=0).stop()
