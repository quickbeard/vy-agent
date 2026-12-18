"""Spike stage 2, questions 4 and 5: the test bot on the Agents SDK, over socket mode.

The same test bot as `bot.py`, but built on the Microsoft 365 Agents SDK, which Vy uses, through
the socket-mode host in `agents_host.py`, instead of on Microsoft's Teams SDK. Use it only in test
chats with made-up content. It records when messages arrive, their IDs and what they are made of
(entity and attachment types), never what they say.

    uv run --project agents agents_bot.py

Its settings are `bot.py`'s: CLIENT_ID, CLIENT_SECRET and TENANT_ID, and the chats it answers in,
TEST_CONVERSATIONS (comma separated), from the environment or the `.env` at the root of the clone.
In a listed chat:

    @bot ping      a reply everyone sees
    @bot private   a reply only you see
    @bot slow      a placeholder now, and the answer after 30 s, sent proactively
    @bot read      reads the chat through Graph and replies with counts only
"""

import asyncio
import contextlib
import json
import logging
import os
import signal
import socket
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

import httpx2
import msal
from agents_host import SocketModeHost
from dotenv import find_dotenv, load_dotenv
from microsoft_agents.activity import Activity, ActivityTypes, ConversationReference
from microsoft_agents.activity.config import load_configuration_from_env
from microsoft_agents.authentication.msal import MsalConnectionManager
from microsoft_agents.hosting.core import TurnContext
from microsoft_agents.hosting.core.security import OutboundHostValidator
from preflight import network_ok
from socket_mode.types import SocketModeCallbacks
from urllib3.connection import HTTPConnection

GRAPH = "https://graph.microsoft.com"
REPLY_HOSTS = {"smba.trafficmanager.net"}
REPLY_SCHEME = "https"
RESULTS = Path(__file__).parent / "results" / "events.jsonl"
SLOW_SECONDS = 30
READ_SECONDS = 20
SEND_SECONDS = 20

# As in bot.py: some networks drop a connection that is unused for about two minutes and tell
# neither side, so MSAL's sign-in connections get keep-alive and a user timeout (milliseconds).
# urllib3 marks the list final; changing it in place is the point.
HTTPConnection.default_socket_options += [  # pyright: ignore[reportAttributeAccessIssue, reportOperatorIssue]
    (socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1),
    (socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 20),
    (socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 10),
    (socket.IPPROTO_TCP, socket.TCP_USER_TIMEOUT, 20_000),
]

_acquire_token_for_client = msal.ConfidentialClientApplication.acquire_token_for_client


def _logged_acquire_token_for_client(
    self: msal.ConfidentialClientApplication, scopes: list[str], *args: object, **kwargs: object
) -> dict[str, Any]:
    """Logs each access token fetched from the sign-in service, not those served from the cache."""
    started = time.monotonic()
    result: dict[str, Any] = _acquire_token_for_client(self, scopes, *args, **kwargs) or {}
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


msal.ConfidentialClientApplication.acquire_token_for_client = _logged_acquire_token_for_client

load_dotenv(find_dotenv(usecwd=True))
APP_ID = os.environ["CLIENT_ID"]
TENANT_ID = os.environ["TENANT_ID"]
connections = MsalConnectionManager(
    config=load_configuration_from_env(
        {
            "CONNECTIONS__SERVICE_CONNECTION__SETTINGS__CLIENTID": APP_ID,
            "CONNECTIONS__SERVICE_CONNECTION__SETTINGS__CLIENTSECRET": os.environ["CLIENT_SECRET"],
            "CONNECTIONS__SERVICE_CONNECTION__SETTINGS__TENANTID": TENANT_ID,
        }
    )
)
allowed = {item.strip() for item in os.getenv("TEST_CONVERSATIONS", "").split(",") if item.strip()}
seen: set[str] = set()
background: set[asyncio.Task[None]] = set()


def record(event: str, **details: object) -> None:
    row = {"at": datetime.now(UTC).isoformat(timespec="milliseconds"), "event": event, **details}
    RESULTS.parent.mkdir(exist_ok=True)
    with RESULTS.open("a") as file:
        file.write(json.dumps(row) + "\n")
    print(" ".join(f"{key}={value}" for key, value in row.items()), flush=True)


def shape(activity: Activity) -> dict[str, object]:
    """What a message is made of, without its text or anyone's name (as in bot.py)."""
    entities = activity.entities or []
    client = next((entity for entity in entities if entity.type == "clientInfo"), None)
    text = activity.text or ""
    return {
        # The SDK gives some types as enums (EntityTypes.MENTION): log their values.
        "entities": ",".join(sorted({str(getattr(e.type, "value", e.type)) for e in entities}))
        or "-",
        "mentions": sum(entity.type == "mention" for entity in entities),
        "attachments": ",".join(
            sorted({attachment.content_type or "?" for attachment in activity.attachments or []})
        )
        or "-",
        "blockquote": "<blockquote" in text,
        "reply_to": activity.reply_to_id is not None,
        "time_zone": bool(client and getattr(client, "timezone", None)),
        "local_time": activity.local_timestamp is not None,
    }


async def graph_count(path: str) -> tuple[int, list[dict[str, object]]]:
    provider = connections.get_default_connection()
    token = await provider.get_access_token(GRAPH, [f"{GRAPH}/.default"])
    async with httpx2.AsyncClient(timeout=20) as client:
        answer = await client.get(
            f"{GRAPH}/v1.0{path}", headers={"Authorization": f"Bearer {token}"}
        )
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


async def answer_later(reference: ConversationReference) -> None:
    """Question 4's proactive half: a message sent after the turn has ended."""
    await asyncio.sleep(SLOW_SECONDS)

    async def send(context: TurnContext) -> None:
        await context.send_activity(f"Done after {SLOW_SECONDS} s.")

    try:
        async with asyncio.timeout(SEND_SECONDS):
            await host.adapter.continue_conversation(
                APP_ID, reference.get_continuation_activity(), send
            )
        record("slow", sent=True)
    except Exception as error:  # reported, not raised: nothing awaits this task
        record("slow", sent=False, error=type(error).__name__)


def reply_host_ok(service_url: str) -> bool:
    parts = urlsplit(service_url)
    return parts.scheme == REPLY_SCHEME and parts.hostname in REPLY_HOSTS


async def on_message(context: TurnContext) -> None:
    activity = context.activity
    conversation = activity.conversation
    channel_data = activity.channel_data if isinstance(activity.channel_data, dict) else {}
    channel_tenant = (channel_data.get("tenant") or {}).get("id")
    if (conversation.tenant_id or channel_tenant) != TENANT_ID:
        record("refused", reason="another tenant")
        return
    if not reply_host_ok(activity.service_url or ""):
        record("refused", reason="unknown reply host", host=urlsplit(activity.service_url).hostname)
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
    seen.add(activity.id or "")
    if not mentioned and conversation.conversation_type != "personal":
        return

    words = (activity.remove_recipient_mention() or "").split()
    command = words[0].lower() if words else ""
    try:
        async with asyncio.timeout(SEND_SECONDS + READ_SECONDS):
            if command == "ping":
                await context.send_activity("pong")
            elif command == "private":
                private = Activity(type=ActivityTypes.message, text="Only you can see this.")
                private.with_targeted_recipient(activity.from_property)
                await context.send_activity(private)
            elif command == "slow":
                await context.send_activity("Working on it…")
                task = asyncio.create_task(answer_later(activity.get_conversation_reference()))
                background.add(task)
                task.add_done_callback(background.discard)
            elif command == "read":
                async with asyncio.timeout(READ_SECONDS):
                    answer = await read_chat(conversation.id)
                await context.send_activity(answer)
            else:
                await context.send_activity("I'm a test bot. Try: ping, private, slow, read.")
        record(
            "replied", command=command if command in {"ping", "private", "slow", "read"} else "help"
        )
    except Exception as error:
        status = getattr(error, "status", None) or getattr(error, "status_code", None)
        record("reply failed", error=type(error).__name__, status=status)


async def on_turn(context: TurnContext) -> None:
    activity = context.activity
    if activity.type == ActivityTypes.message:
        await on_message(context)
    elif activity.type == ActivityTypes.installation_update:
        # Whether Teams tells the bot when it is installed for a person or a chat, and how often.
        record(
            "install",
            action=activity.action,
            kind=activity.conversation.conversation_type,
            conversation=activity.conversation.id,
        )
    elif activity.type == ActivityTypes.conversation_update:
        me = activity.recipient.id if activity.recipient else None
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


async def on_turn_error(context: TurnContext, error: Exception) -> None:
    # Replaces the SDK's default, which posts the exception's text into the chat.
    del context
    record("turn failed", error=type(error).__name__)


host = SocketModeHost(
    app_id=APP_ID,
    connections=connections,
    on_turn=on_turn,
    host_validator=OutboundHostValidator(
        sorted(REPLY_HOSTS), enabled=True, include_default_microsoft_hosts=False
    ),
    callbacks=SocketModeCallbacks(
        on_ready=lambda geo, _frame: record("socket ready", region=geo),
        on_disconnected=lambda geo, _error, terminal: record(
            "socket lost", region=geo, terminal=terminal
        ),
        on_reconnected=lambda geo: record("socket back", region=geo),
    ),
)
host.adapter.on_turn_error = on_turn_error


async def main() -> None:
    # Silent, as in bot.py, apart from the host's own warnings, which hold no content.
    logging.getLogger().setLevel(logging.CRITICAL)
    logging.getLogger("agents_host").setLevel(logging.WARNING)
    if not await network_ok():
        raise SystemExit("Stopped before sending any credential.")
    # Kubernetes stops a pod with SIGTERM, which a container's first process ignores by default.
    running = asyncio.create_task(host.serve())
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, running.cancel)
    print(f"Test chats listed: {len(allowed)}. Stop with Ctrl+C.", flush=True)
    with contextlib.suppress(asyncio.CancelledError):  # the SIGTERM above
        await running
    record("stopped")


if __name__ == "__main__":
    asyncio.run(main())
