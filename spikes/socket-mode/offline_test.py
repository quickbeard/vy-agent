"""Runs the test bot's logic with made-up messages and faked network calls.

uv run offline_test.py
"""

import asyncio
import json
import os
import subprocess
import sys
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


def event(number: int, kind: str, conversation: str, **fields: object) -> SocketActivityEnvelope:
    me = {"id": f"28:{os.environ['CLIENT_ID']}", "name": "bot"}
    return SocketActivityEnvelope(
        envelope_id=str(number),
        type="activity",
        ack_required=True,
        payload={
            "type": kind,
            "id": str(number),
            "channelId": "msteams",
            "serviceUrl": "https://smba.trafficmanager.net/apac/",
            "from": {"id": "29:user", "name": "Tester"},
            "recipient": me,
            "conversation": {
                "id": conversation,
                "conversationType": "personal",
                "tenantId": "tenant-a",
            },
            "channelData": {"tenant": {"id": "tenant-a"}},
            **fields,
        },
    )


async def deliver(envelope: SocketActivityEnvelope) -> list[tuple[str, str, str]]:
    calls.clear()
    assert bot.app.socket_mode is not None
    reply = await bot.app.socket_mode._handle_envelope(envelope)
    await asyncio.sleep(0.05)
    assert reply is not None and reply.status == 200, reply
    return list(calls)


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
    quoted = message(9, "ping")
    quoted.payload["text"] = (
        '<blockquote itemtype="http://schema.skype.com/Reply">quoted-marker</blockquote>'
        "<at>bot</at> ping"
    )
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
    await deliver(event(10, "installationUpdate", "a:personal", action="add"))
    await deliver(
        event(11, "conversationUpdate", "19:listed@thread.v2", membersAdded=[{"id": "29:user"}])
    )

    log = bot.RESULTS.read_text()
    rows = [json.loads(line) for line in log.splitlines()]
    shaped = next(row for row in rows if row["event"] == "message" and row["id"] == "9")
    assert shaped["entities"] == "clientInfo,mention,quotedReply" and shaped["mentions"] == 1, (
        shaped
    )
    assert shaped["attachments"] == "text/html" and shaped["blockquote"] is True, shaped
    assert shaped["time_zone"] is True and shaped["local_time"] is False, shaped
    assert {"event": "install", "action": "add", "kind": "personal"}.items() <= next(
        row for row in rows if row["event"] == "install"
    ).items()
    members = next(row for row in rows if row["event"] == "members")
    assert members["added"] == 1 and members["bot_added"] is False, members
    for secret in ("marker-text", "Tester", "quoted-marker", "Quoted Person", "Asia/Saigon"):
        assert secret not in log, f"content, a name or a time zone was logged: {secret}"
    print("All checks passed.")


stops_on_sigterm("bot", "httpx2")
asyncio.run(main())
