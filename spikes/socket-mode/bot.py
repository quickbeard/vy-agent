"""Spike questions 2, 4 and 5: do group-chat messages arrive over the socket, do replies work, and
is any message lost or delivered twice when the bot restarts?

A throwaway test bot on Microsoft's unmodified Teams SDK. Use it only in test chats with made-up
content. It records when messages arrive, their IDs and what they are made of (entity and
attachment types), never what they say.

    uv run bot.py

Every conversation is ignored, apart from noting that something arrived, until its ID is listed in
`TEST_CONVERSATIONS` (comma separated) in the `.env` at the root of the clone. Then, in that chat:

    @bot ping      a reply everyone sees
    @bot private   a reply only you see
    @bot slow      a placeholder now, and the answer after 30 s (the socket's own limit is 25 s)
    @bot read      reads the chat through Graph and replies with counts only
"""

import asyncio
import json
import logging
import os
import signal
import socket
import sys
import time
import warnings
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

warnings.filterwarnings("ignore")


# Kubernetes stops a pod with SIGTERM, which a container's first process ignores until it handles
# it. A pod told to stop while still starting would otherwise carry on, connect its sockets and be
# killed when its grace period ends (research note, finding 10). So the bot exits on SIGTERM from
# the handler's line below, before the slow imports; main() hands the signal to the event loop once it serves.
def _stop_while_starting(*_: object) -> None:
    # One line for the log, so a pod stopped while starting doesn't look like one that never ran.
    # Written directly: print can't safely be re-entered from a signal handler.
    try:
        at = datetime.now(UTC).isoformat(timespec="milliseconds")
        os.write(1, f"at={at} event=stopped phase=starting\n".encode())
    finally:
        sys.exit(0)  # whatever happened to the line, the bot stops


signal.signal(signal.SIGTERM, _stop_while_starting)

import httpx2  # noqa: E402
import msal  # noqa: E402
from microsoft_teams.api import (  # noqa: E402
    ClientInfoEntity,
    ConversationUpdateActivity,
    InstallUpdateActivity,
    MentionEntity,
    MessageActivity,
    MessageActivityInput,
)
from microsoft_teams.apps import ActivityContext, App  # noqa: E402
from preflight import network_ok  # noqa: E402
from urllib3.connection import HTTPConnection  # noqa: E402

GRAPH = "https://graph.microsoft.com/v1.0"
REPLY_HOSTS = {"smba.trafficmanager.net"}
RESULTS = Path(__file__).parent / "results" / "events.jsonl"
SLOW_SECONDS = 30
READ_SECONDS = 20

# Some networks drop a connection that is unused for about two minutes, and tell neither side. The
# SDK keeps its connections to the sign-in service open and sets no time limit on them, so the next
# token request would hang for many minutes. Keep-alive stops the connection from looking unused,
# and the user timeout (in milliseconds) ends one that gets no answer. Changed in place, because
# urllib3 took this list as a default when it was imported.
HTTPConnection.default_socket_options += [
    (socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1),
    (socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 20),
    (socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 10),
    (socket.IPPROTO_TCP, socket.TCP_USER_TIMEOUT, 20_000),
]


_acquire_token_for_client = msal.ConfidentialClientApplication.acquire_token_for_client


def _logged_acquire_token_for_client(
    self: msal.ConfidentialClientApplication, scopes: list[str], *args: object, **kwargs: object
) -> dict[str, object]:
    """Logs each access token fetched from the sign-in service, not those served from the cache."""
    started = time.monotonic()
    result = _acquire_token_for_client(self, scopes, *args, **kwargs)
    if result.get("token_source") != "cache":
        record(
            "token",
            service=urlsplit(scopes[0]).hostname,
            fetched="access_token" in result,
            seconds=round(time.monotonic() - started, 2),
            expires_in=result.get("expires_in"),
            error=result.get("error"),
        )
    return result


# The SDK fetches its tokens through MSAL, and logs nothing about them.
msal.ConfidentialClientApplication.acquire_token_for_client = _logged_acquire_token_for_client
app = App(socket_mode=True)
allowed = {item.strip() for item in os.getenv("TEST_CONVERSATIONS", "").split(",") if item.strip()}
seen: set[str] = set()
background: set[asyncio.Task[None]] = set()


def record(event: str, **details: object) -> None:
    row = {"at": datetime.now(UTC).isoformat(timespec="milliseconds"), "event": event, **details}
    RESULTS.parent.mkdir(exist_ok=True)
    with RESULTS.open("a") as file:
        file.write(json.dumps(row) + "\n")
    print(" ".join(f"{key}={value}" for key, value in row.items()), flush=True)


def shape(activity: MessageActivity) -> dict[str, object]:
    """What a message is made of, without its text or anyone's name.

    For the plan's open questions: what a pasted mention, a quoted or forwarded message and the
    sender's time zone look like when they reach a bot.
    """
    entities = activity.entities or []
    client = next((entity for entity in entities if isinstance(entity, ClientInfoEntity)), None)
    text = activity.text or ""
    return {
        "entities": ",".join(sorted({str(getattr(e, "type", "?")) for e in entities})) or "-",
        "mentions": sum(isinstance(entity, MentionEntity) for entity in entities),
        "attachments": ",".join(
            sorted({attachment.content_type or "?" for attachment in activity.attachments or []})
        )
        or "-",
        "blockquote": "<blockquote" in text,
        "reply_to": activity.reply_to_id is not None,
        "time_zone": bool(client and client.timezone),
        "local_time": activity.local_timestamp is not None,
    }


async def graph_count(path: str) -> tuple[int, list[dict[str, object]]]:
    token = await app.token_provider.get_app_token(
        "https://graph.microsoft.com/.default", os.environ["TENANT_ID"]
    )
    async with httpx2.AsyncClient(timeout=20) as client:
        answer = await client.get(f"{GRAPH}{path}", headers={"Authorization": f"Bearer {token}"})
    return answer.status_code, answer.json().get("value", []) if answer.is_success else []


async def read_chat(conversation_id: str) -> str:
    chat = quote(conversation_id, safe="")
    status, messages = await graph_count(f"/chats/{chat}/messages?$top=20")
    member_status, members = await graph_count(f"/chats/{chat}/members")
    with_history = sum("visibleHistoryStartDateTime" in member for member in members)
    record(
        "graph",
        messages_status=status,
        messages=len(messages),
        members_status=member_status,
        members=len(members),
    )
    return (
        f"Messages: HTTP {status}, {len(messages)} read. "
        f"Members: HTTP {member_status}, {len(members)} read, {with_history} with a visible-history date."
    )


async def answer_later(conversation_id: str, service_url: str) -> None:
    await asyncio.sleep(SLOW_SECONDS)
    try:
        await app.send(conversation_id, f"Done after {SLOW_SECONDS} s.", service_url=service_url)
        record("slow", sent=True)
    except Exception as error:  # reported, not raised: nothing awaits this task
        record("slow", sent=False, error=type(error).__name__)


@app.on_message
async def on_message(ctx: ActivityContext[MessageActivity]) -> None:
    activity = ctx.activity
    conversation = activity.conversation
    tenant = (
        activity.channel_data.tenant.id
        if activity.channel_data and activity.channel_data.tenant
        else None
    )
    if (conversation.tenant_id or tenant) != os.environ["TENANT_ID"]:
        record("refused", reason="another tenant")
        return
    service_url = activity.service_url or ""
    if urlsplit(service_url).scheme != "https" or urlsplit(service_url).hostname not in REPLY_HOSTS:
        record("refused", reason="unknown reply host", host=urlsplit(service_url).hostname)
        return

    mentioned = activity.is_recipient_mentioned()
    delay = (datetime.now(UTC) - activity.timestamp).total_seconds() if activity.timestamp else None
    record(
        "message",
        id=activity.id,
        kind=conversation.conversation_type,
        mentioned=mentioned,
        delay_s=round(delay, 2) if delay is not None else None,
        duplicate=activity.id in seen,
        listed=conversation.id in allowed,
        conversation=conversation.id,
        **shape(activity),
    )
    if activity.id in seen or conversation.id not in allowed:
        return
    seen.add(activity.id)
    if not mentioned and conversation.conversation_type != "personal":
        return

    words = (activity.strip_mentions_text().text or "").split()
    command = words[0].lower() if words else ""
    try:
        if command == "ping":
            await ctx.send("pong")
        elif command == "private":
            await ctx.send(
                MessageActivityInput(text="Only you can see this.").with_recipient(
                    activity.from_, True
                )
            )
        elif command == "slow":
            await ctx.send("Working on it…")
            task = asyncio.create_task(answer_later(conversation.id, service_url))
            background.add(task)
            task.add_done_callback(background.discard)
        elif command == "read":
            async with asyncio.timeout(READ_SECONDS):
                answer = await read_chat(conversation.id)
            await ctx.send(answer)
        else:
            await ctx.send("I'm a test bot. Try: ping, private, slow, read.")
        record(
            "replied", command=command if command in {"ping", "private", "slow", "read"} else "help"
        )
    except Exception as error:
        status = getattr(getattr(error, "response", None), "status_code", None)
        record("reply failed", error=type(error).__name__, status=status)


@app.on_installation_update
async def on_installation_update(ctx: ActivityContext[InstallUpdateActivity]) -> None:
    # Whether Teams tells the bot when it is installed for a person or a chat, and how often.
    activity = ctx.activity
    record(
        "install",
        action=activity.action,
        kind=activity.conversation.conversation_type,
        conversation=activity.conversation.id,
    )


@app.on_conversation_update
async def on_conversation_update(ctx: ActivityContext[ConversationUpdateActivity]) -> None:
    activity = ctx.activity
    me = activity.recipient.id
    added = activity.members_added or []
    removed = activity.members_removed or []
    record(
        "members",
        kind=activity.conversation.conversation_type,
        added=len(added),
        removed=len(removed),
        bot_added=any(member.id == me for member in added),
        bot_removed=any(member.id == me for member in removed),
        conversation=activity.conversation.id,
    )


async def main() -> None:
    logging.getLogger().setLevel(logging.CRITICAL)
    if not await network_ok():
        raise SystemExit("Stopped before sending any credential.")
    socket = app.socket_mode
    if socket is None:
        raise SystemExit("Socket mode is off.")
    socket.events.on("ready", lambda event: record("socket ready", region=event.geo))
    socket.events.on(
        "disconnected",
        lambda event: record("socket lost", region=event.geo, terminal=event.terminal),
    )
    socket.events.on("reconnected", lambda event: record("socket back", region=event.geo))
    # Kubernetes stops a pod with SIGTERM, which a container's first process ignores by default.
    running = asyncio.create_task(app.start())
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, running.cancel)
    print(f"Test chats listed: {len(allowed)}. Stop with Ctrl+C.", flush=True)
    await running
    record("stopped")


if __name__ == "__main__":
    asyncio.run(main())
