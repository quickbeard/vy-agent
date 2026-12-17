"""Spike question 1: can this bot open its Teams sockets from this network?

Opens one socket per region with Microsoft's unmodified Teams SDK, holds them for a while, then
closes them. It sends no messages. Credentials come from the `.env` at the root of the clone.

    uv run connection_test.py [seconds to hold, default 60]
"""

import asyncio
import logging
import re
import sys
import time
import warnings

warnings.filterwarnings("ignore")

from microsoft_teams.apps import App  # noqa: E402
from microsoft_teams.apps.socket_mode import SocketModeOptions  # noqa: E402
from preflight import REGIONS, network_ok  # noqa: E402

CONNECT_TIMEOUT = 45


class Hosts(logging.Handler):
    """Collects the host names the SDK connects to, and nothing else from its log lines."""

    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.seen: set[str] = set()

    def emit(self, record: logging.LogRecord) -> None:
        self.seen.update(re.findall(r"(?:https|wss)://([^/\s:]+)", record.getMessage()))


async def try_region(region: str, hold: int) -> tuple[bool, str]:
    app = App(socket_mode=SocketModeOptions(geos=(region,)))
    if app.socket_mode is None or app.id is None:
        return False, "no credentials: is CLIENT_ID set in .env?"
    ready, drops = asyncio.Event(), []
    app.socket_mode.events.on("ready", lambda _: ready.set())
    app.socket_mode.events.on("disconnected", lambda e: drops.append(type(e.error).__name__))
    began = time.monotonic()
    running = asyncio.create_task(app.start())
    waiting = asyncio.create_task(ready.wait())
    try:
        await asyncio.wait(
            {running, waiting}, timeout=CONNECT_TIMEOUT, return_when=asyncio.FIRST_COMPLETED
        )
        if not ready.is_set():
            error = running.exception() if running.done() else None
            return (
                False,
                f"{type(error).__name__}: {error}"
                if error
                else f"no answer in {CONNECT_TIMEOUT} s",
            )
        took = time.monotonic() - began
        await asyncio.sleep(hold)
        state = app.socket_mode.status
        return (
            state == "ready" and not drops,
            f"ready in {took:.1f} s; after {hold} s: {state}, {len(drops)} drops",
        )
    finally:
        waiting.cancel()
        if not running.done():
            await app.stop()
        await asyncio.gather(running, waiting, return_exceptions=True)


async def main() -> int:
    hold = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    logging.getLogger().setLevel(logging.CRITICAL)
    hosts = Hosts()
    negotiate = logging.getLogger("microsoft_teams.apps.socket_mode.negotiate")
    negotiate.setLevel(logging.DEBUG)
    negotiate.propagate = False
    negotiate.addHandler(hosts)

    if not await network_ok():
        print("Stopped before sending any credential.")
        return 1

    probe = App()
    try:
        token = await probe.token_provider.get_app_token()
    except Exception as error:
        print(f"FAIL  sign-in: {type(error).__name__}: {error}")
        return 1
    print(f"{'ok  ' if token else 'FAIL'}  sign-in: bot token {'received' if token else 'missing'}")
    if not token:
        return 1

    results = await asyncio.gather(*(try_region(region, hold) for region in REGIONS))
    for region, (passed, detail) in zip(REGIONS, results, strict=True):
        print(f"{'ok  ' if passed else 'FAIL'}  {region}: {detail}")
    print("hosts used:", ", ".join(sorted(hosts.seen)) or "none")
    return 0 if all(passed for passed, _ in results) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
