"""Runs the stage-2 bot's logic with made-up envelopes, a local stand-in for Teams' reply service,
and faked tokens and Graph calls. Nothing leaves the machine.

uv run --project agents agents_offline_test.py
"""

import asyncio
import json
import os
import subprocess
import sys
import tempfile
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
import httpx2
from aiohttp import web
from microsoft_agents.authentication.msal import MsalAuth
from socket_mode.types import SocketActivityEnvelope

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
