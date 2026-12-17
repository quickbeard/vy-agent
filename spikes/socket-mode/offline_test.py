"""Runs the test bot's logic with made-up messages and faked network calls.

uv run offline_test.py
"""

import asyncio
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path

os.environ |= {
    "CLIENT_ID": "00000000-0000-0000-0000-00000000000a",
    "CLIENT_SECRET": "not-a-secret",
    "TENANT_ID": "tenant-a",
    "TEST_CONVERSATIONS": "19:listed@thread.v2",
}

import bot
import httpx2
from microsoft_teams.apps.socket_mode.types import SocketActivityEnvelope

bot.RESULTS = Path(tempfile.mkdtemp()) / "events.jsonl"
bot.SLOW_SECONDS = 0
calls: list[tuple[str, str, str]] = []


async def fake_send(
    _: httpx2.AsyncClient, request: httpx2.Request, **__: object
) -> httpx2.Response:
    calls.append((request.method, str(request.url), request.content.decode()))
    body = (
        {"value": [{"id": "1"}, {"visibleHistoryStartDateTime": "x"}]}
        if request.method == "GET"
        else {"id": "sent"}
    )
    return httpx2.Response(200, json=body, request=request)


async def fake_token(*_: object, **__: object) -> str:
    return "fake-token"


def message(
    number: int,
    text: str,
    *,
    mention: bool = True,
    chat: str = "19:listed@thread.v2",
    tenant: str = "tenant-a",
    service: str = "https://smba.trafficmanager.net/apac/",
) -> SocketActivityEnvelope:
    me = {"id": f"28:{os.environ['CLIENT_ID']}", "name": "bot"}
    entities = [{"type": "mention", "text": "<at>bot</at>", "mentioned": me}] if mention else []
    return SocketActivityEnvelope(
        envelope_id=str(number),
        type="message",
        ack_required=True,
        payload={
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


async def deliver(envelope: SocketActivityEnvelope) -> list[tuple[str, str, str]]:
    calls.clear()
    assert bot.app.socket_mode is not None
    reply = await bot.app.socket_mode._handle_envelope(envelope)
    await asyncio.sleep(0.05)
    assert reply is not None and reply.status == 200, reply
    return list(calls)


async def main() -> None:
    httpx2.AsyncClient.send = fake_send  # type: ignore[method-assign]
    bot.app._token_manager.get_app_token = fake_token  # type: ignore[method-assign]
    await bot.app.initialize()

    sent = await deliver(message(1, "ping"))
    assert len(sent) == 1 and "pong" in sent[0][2] and "isTargetedActivity" not in sent[0][1], sent
    assert await deliver(message(1, "ping")) == [], "a duplicate was answered"
    sent = await deliver(message(2, "private"))
    assert len(sent) == 1 and "isTargetedActivity=true" in sent[0][1] and "29:user" in sent[0][2], (
        sent
    )
    sent = await deliver(message(3, "slow"))
    assert len(sent) == 2 and "Done after" in sent[1][2], sent
    sent = await deliver(message(4, "read"))
    assert [call[0] for call in sent] == ["GET", "GET", "POST"] and "HTTP 200, 2 read" in sent[2][
        2
    ], sent
    assert await deliver(message(5, "marker-text", mention=False)) == [], (
        "answered without a mention"
    )
    assert await deliver(message(6, "ping", chat="19:other@thread.v2")) == [], (
        "answered in an unlisted chat"
    )
    assert await deliver(message(7, "ping", tenant="tenant-b")) == [], "answered another tenant"
    assert await deliver(message(8, "ping", service="https://evil.example.com/")) == [], (
        "sent a token to an unknown host"
    )
    log = bot.RESULTS.read_text()
    assert "marker-text" not in log and "Tester" not in log, "content or a name was logged"
    print("All checks passed.")


asyncio.run(main())
