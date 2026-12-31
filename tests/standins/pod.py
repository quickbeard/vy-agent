"""One pod of Vy for a test: composed from made-up settings, serving on loopback, with a stand-in
for the reply service beside it. Activities go in through the messaging endpoint, as they do
from the Agents Playground."""

import asyncio
import os
import socket
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any, cast

import httpx
import pytest

from tests.standins.reply_service import ReplyService
from vy_agent.app import App
from vy_agent.delivery.http.messaging import ROUTE
from vy_agent.outbound.sign_in import SignIn
from vy_agent.settings import Settings, load_settings
from vy_agent.state.redis_store import RedisStore

# Made-up credentials. No phase before 4 serves a pod that has them: a test may still compose one.
BOT = {
    "VY_CLIENT_ID": "11111111-1111-4111-8111-111111111111",
    "VY_TENANT_ID": "22222222-2222-4222-8222-222222222222",
    "VY_CLIENT_SECRET": "made-up-secret-7c3e",
}


def free_port() -> int:
    """A port nothing listens on now."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def made_up_settings(monkeypatch: pytest.MonkeyPatch, **env: str) -> Settings:
    """Vy's settings from `env` alone, checked as at a start: with none, the local mode."""
    for name in list(os.environ):
        if name.startswith("VY_"):
            monkeypatch.delenv(name)
    for name, value in {"VY_HTTP_PORT": str(free_port()), **env}.items():
        monkeypatch.setenv(name, value)
    return load_settings(None)


class NoSignIn:
    """A stand-in for the sign-in of a pod with made-up credentials: it reaches no service."""

    def __init__(self) -> None:
        self.keeping_fresh = False
        self.stopped = False

    async def token(self, scope: str) -> str:
        del scope
        return "made-up-bot-token"

    async def keep_fresh(self) -> None:
        self.keeping_fresh = True
        try:
            await asyncio.Event().wait()
        finally:
            self.stopped = True


async def until(condition: Callable[[], object], *, seconds: float = 10.0) -> None:
    """Waits until `condition` holds, for a state that nothing announces."""
    async with asyncio.timeout(seconds):
        while not condition():  # noqa: ASYNC110 - a test's wait for a state nothing announces
            await asyncio.sleep(0.005)


class RunningPod:
    """A pod that is serving, and the two ends a test holds: its endpoint and its replies."""

    def __init__(self, app: App, client: httpx.AsyncClient, service: ReplyService | None) -> None:
        self.app = app
        self._client = client
        self.service = service
        # An activity is handled after it is acknowledged, so an answer in hand does not mean
        # its task has begun. Both are counted, so that a test can wait for the second.
        self._acknowledged = 0
        self._started = 0
        start = app.inflight.start

        def counted(activity_id: str | None, work: Any) -> Any:
            self._started += 1
            return start(activity_id, work)

        app.inflight.start = counted  # pyright: ignore[reportAttributeAccessIssue]  # a test's count of starts

    async def post(self, body: dict[str, Any]) -> httpx.Response:
        """Posts one activity, with the stand-in as its reply address where there is one."""
        if self.service is not None:
            body = {**body, "serviceUrl": self.service.url}
        answer = await self._client.post(ROUTE, json=body)
        if answer.status_code in (202, 501):
            self._acknowledged += 1
        return answer

    async def send(self, body: dict[str, Any]) -> int:
        """Posts one activity and waits until Vy has done with it. Returns the status."""
        status = (await self.post(body)).status_code
        await self.settled()
        return status

    async def settled(self) -> None:
        """Waits until every activity that was acknowledged has been started and has ended."""
        await until(lambda: self._started >= self._acknowledged and not len(self.app.inflight))

    @property
    def replies(self) -> list[str]:
        assert self.service is not None
        return [str(activity["text"]) for activity in self.service.activities]


@asynccontextmanager
async def running_pod(
    settings: Settings,
    service: ReplyService | None = None,
    *,
    sign_in: NoSignIn | None = None,
    shared: RedisStore | None = None,
) -> AsyncIterator[RunningPod]:
    """Starts one pod from `settings` and stops it at the end."""
    app = App(settings, sign_in=cast(SignIn | None, sign_in), shared=shared)
    await app.start()
    try:
        address = f"http://127.0.0.1:{app.delivery.port}"
        async with httpx.AsyncClient(base_url=address, trust_env=False) as client:
            yield RunningPod(app, client, service)
    finally:
        await app.stop()
