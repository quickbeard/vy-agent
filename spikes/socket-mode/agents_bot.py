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
    @bot edit      a private placeholder now, replaced by the answer 5 s later
    @bot remove    a private message now, deleted 5 s later
    @bot unflagged a private placeholder now, edited 5 s later without the targeted flag
    @bot swaptest  the handover experiment: renews every socket every 10 s, in three phases of
                   9 minutes each (or `swaptest 5` for 5), then goes back to normal
    @bot podswap   the probe of a handover between pods: the other pod closes its connections,
                   then the two hand this pod's connections back and forth by name, 50 times
                   (or `podswap 20` for 20), one every 20 s, then both connect again

The probe needs HANDOVER_PEERS, the name that lists every pod's address (the test deployment's
headless Service), and the port of `handover.py` open between the pods; without it, the bot
listens on no port.

With HANDOVER_PEERS set, the bot also hands its connections over when it is told to stop (the
research note, "The handover on a pod's stop"). A bot that starts while another pod holds
connections opens none and waits up to 90 s to be handed some. On SIGTERM a bot looks for such a
pod for up to 15 s, gives it its connections by name, goes on handling until they are quiet and
then closes. STOP_GRACE_SECONDS is the pod's termination grace period (30 if unset): 5 s before
it ends, the bot closes whatever it is waiting for.

SPIKE_MARKER, if set, is a made-up word to put in a message that someone then quotes or forwards:
each message's log line then says whether the word is in its text, in its HTML or in a quote's
preview, as yes or no. With the HTML's tag and attribute names, that shows where another person's
words travel, without logging them.
"""

import asyncio
import contextlib
import json
import logging
import os
import signal
import socket
import sys
import time
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit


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

import certifi  # noqa: E402
import handover  # noqa: E402
import httpx2  # noqa: E402
import msal  # noqa: E402
from agents_host import (  # noqa: E402
    BOT_FRAMEWORK,
    DEFAULT_HANDOFF,
    SocketModeHost,
    current_envelope,
    current_generation,
    current_region,
)
from dotenv import find_dotenv, load_dotenv  # noqa: E402
from microsoft_agents.activity import (  # noqa: E402
    Activity,
    ActivityTypes,
    ChannelAccount,
    ConversationReference,
)
from microsoft_agents.activity.config import load_configuration_from_env  # noqa: E402
from microsoft_agents.authentication.msal import MsalConnectionManager  # noqa: E402
from microsoft_agents.hosting.core import TurnContext  # noqa: E402
from microsoft_agents.hosting.core.security import OutboundHostValidator  # noqa: E402
from preflight import network_ok  # noqa: E402
from socket_mode.types import SocketModeCallbacks  # noqa: E402
from urllib3.connection import HTTPConnection  # noqa: E402

GRAPH = "https://graph.microsoft.com"
REPLY_HOSTS = {"smba.trafficmanager.net"}
REPLY_SCHEME = "https"
RESULTS = Path(__file__).parent / "results" / "events.jsonl"
SLOW_SECONDS = 30
EDIT_SECONDS = 5
# The handover experiment (research note, finding 11). Each phase renews every socket every
# SWAP_PERIOD seconds: as the transport does it (the new connection names the old one, which stays
# open 5 s), then without the name, then without the name and with the old one closed at once,
# which is what a pod's stop does today.
SWAP_PERIOD = 10.0
SWAP_PHASES = (
    ("replace", True, DEFAULT_HANDOFF),
    ("plain", False, DEFAULT_HANDOFF),
    ("abrupt", False, 0.0),
)
SWAP_START_SECONDS = 2.0
# The probe of a handover between pods: PODSWAP_COUNT handovers, PODSWAP_PERIOD seconds apart.
PODSWAP_COUNT = 50
PODSWAP_PERIOD = 20.0
# The handover on a stop: the pod's termination grace period, and what the bot keeps back of it
# for closing and exiting.
STOP_GRACE_SECONDS = float(os.getenv("STOP_GRACE_SECONDS", "30"))
STOP_MARGIN_SECONDS = 5.0
# How often the longest silence on each region's connections is logged: it says how often the
# service sends anything on an idle connection (research note, finding 13). 0 turns it off.
FRAMES_SECONDS = float(os.getenv("FRAMES_SECONDS", "600"))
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
MARKER = os.getenv("SPIKE_MARKER", "").strip()
HANDOVER_PEERS = os.getenv("HANDOVER_PEERS", "").strip()
HANDOVER_KEY = handover.key_from(os.environ["CLIENT_SECRET"])
seen: set[str] = set()
background: set[asyncio.Task[None]] = set()


def record(event: str, **details: object) -> None:
    row = {"at": datetime.now(UTC).isoformat(timespec="milliseconds"), "event": event, **details}
    RESULTS.parent.mkdir(exist_ok=True)
    with RESULTS.open("a") as file:
        file.write(json.dumps(row) + "\n")
    print(" ".join(f"{key}={value}" for key, value in row.items()), flush=True)


class _Names(HTMLParser):
    """Collects an HTML document's tag and attribute names, never its text or values."""

    def __init__(self) -> None:
        super().__init__()
        self.names: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.names.add(tag)
        self.names.update(f"@{name}" for name, _ in attrs)


def _extra(entity: object, *keys: str) -> dict[str, object]:
    """A field the SDK keeps as an extra on an entity, such as a quoted reply (`quoted_reply`)."""
    extras = getattr(entity, "model_extra", None) or {}
    value = next((extras[key] for key in keys if key in extras), None)
    return value if isinstance(value, dict) else {}


def where_marker_is(activity: Activity) -> dict[str, object]:
    """Where SPIKE_MARKER appears, and the HTML's markup names: yes or no, and names only."""
    html = [
        attachment.content
        for attachment in activity.attachments or []
        if attachment.content_type == "text/html" and isinstance(attachment.content, str)
    ]
    names = _Names()
    for document in html:
        names.feed(document)
    found: dict[str, object] = {"html_names": ",".join(sorted(names.names)[:40]) or "-"}
    if MARKER:
        previews = [
            str(_extra(entity, "quoted_reply", "quotedReply").get("preview") or "")
            for entity in activity.entities or []
        ]
        found |= {
            "marker_text": MARKER in (activity.text or ""),
            "marker_html": any(MARKER in document for document in html),
            "marker_quote": any(MARKER in preview for preview in previews),
        }
    return found


def text_structure(activity: Activity) -> dict[str, object]:
    """Where the mention and the first word after it sit in the text, as offsets, and its tags.

    For a quoted reply whose command wasn't recognized: whether something, such as a placeholder
    for the quote, comes before the mention or between it and the command. Never the text.
    """
    text = activity.text or ""
    names = _Names()
    names.feed(text)
    start = text.find("<at")
    end = text.find("</at>", max(start, 0))
    after = end + len("</at>") if start >= 0 and end >= 0 else -1
    rest = text[after:] if after >= 0 else ""
    word = after + len(rest) - len(rest.lstrip()) if rest.strip() else -1
    return {
        "text_len": len(text),
        "text_tags": ",".join(sorted(names.names)) or "-",
        "mention_at": start,
        "word_at": word,
        "word_is_tag": word >= 0 and text[word] == "<",
    }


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
        "region": current_region.get(),
        "gen": current_generation.get(),
        "envelope": current_envelope.get(),
        **where_marker_is(activity),
        **text_structure(activity),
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
        with_history=with_history,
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


async def targeted_call(
    method: str,
    reference: ConversationReference,
    activity_id: str,
    body: dict[str, Any] | None,
    *,
    targeted: bool = True,
) -> tuple[int, str | None]:
    """Edits or deletes a private (targeted) message, as Vy's own call.

    Teams edits and deletes a targeted message only when the call carries the flag the send uses,
    `?isTargetedActivity=true`, and an edit carries no recipient. The Agents SDK's own
    `update_activity` and `delete_activity` add no flag (1.10.0 and 1.11.0), so Vy makes these two
    calls itself, as Microsoft's Teams SDK does. Nothing here is particular to socket mode.
    `targeted=False` leaves the flag out, for the one check that asks what Teams does then.
    Returns the status and, for an error, the code in its body (Teams' own, no content).
    """
    service_url = reference.service_url or ""
    if not reply_host_ok(service_url):
        raise ValueError("reply host not allowed")
    provider = connections.get_default_connection()
    token = await provider.get_access_token(BOT_FRAMEWORK, [f"{BOT_FRAMEWORK}/.default"])
    conversation_id = reference.conversation.id if reference.conversation else ""
    url = f"{service_url.rstrip('/')}/v3/conversations/{conversation_id}/activities/{activity_id}"
    async with httpx2.AsyncClient(
        timeout=SEND_SECONDS, verify=certifi.where(), trust_env=False
    ) as client:
        answer = await client.request(
            method,
            url,
            params={"isTargetedActivity": "true"} if targeted else None,
            headers={"Authorization": f"Bearer {token}"},
            json=body,
        )
    code = None
    if answer.status_code >= 400:
        with contextlib.suppress(ValueError, AttributeError):
            code = (answer.json().get("error") or {}).get("code")
    return answer.status_code, code


async def edit_later(
    reference: ConversationReference, placeholder_id: str | None, recipient: ChannelAccount
) -> None:
    """The plan's private delivery: replace a private placeholder with the answer.

    The edit goes through `targeted_call`, with no recipient in the body. If Teams refuses it,
    the plan's fallback runs: the answer as a second private message, and the placeholder deleted.
    """
    await asyncio.sleep(EDIT_SECONDS)
    text = f"Done after {EDIT_SECONDS} s (only you can see this)."
    if not placeholder_id:
        record("edit", updated=False, reason="the send returned no ID")
        return
    started = time.monotonic()
    try:
        status, code = await targeted_call(
            "PUT", reference, placeholder_id, {"type": "message", "text": text}
        )
    except Exception as error:  # reported, not raised: nothing awaits this task
        record("edit", updated=False, error=type(error).__name__)
        return
    updated = status in (200, 201, 202)
    record(
        "edit",
        updated=updated,
        status=status,
        code=code,
        seconds=round(time.monotonic() - started, 2),
    )
    if updated:
        return

    async def send_answer(context: TurnContext) -> None:
        answer = Activity(type=ActivityTypes.message, text=text)
        answer.with_targeted_recipient(recipient)
        await context.send_activity(answer)

    try:
        async with asyncio.timeout(2 * SEND_SECONDS):
            await host.adapter.continue_conversation(
                APP_ID, reference.get_continuation_activity(), send_answer
            )
        status, code = await targeted_call("DELETE", reference, placeholder_id, None)
        record(
            "edit fallback", sent=True, deleted=status in (200, 202, 204), status=status, code=code
        )
    except Exception as error:
        record("edit fallback", error=type(error).__name__)


async def unflagged_edit_later(
    reference: ConversationReference, placeholder_id: str | None
) -> None:
    """Asks whether Teams refuses an edit of a private message that lacks the targeted flag.

    The same edit as `edit_later`, with no recipient in the body, but without
    `?isTargetedActivity=true`. If Teams refuses it, a bug that drops the flag fails safely. If
    Teams accepts it, the question is what the chat's other members then see. No fallback: the
    placeholder stays as Teams leaves it.
    """
    await asyncio.sleep(EDIT_SECONDS)
    if not placeholder_id:
        record("unflagged edit", updated=False, reason="the send returned no ID")
        return
    text = f"Edited without the targeted flag after {EDIT_SECONDS} s."
    started = time.monotonic()
    try:
        status, code = await targeted_call(
            "PUT", reference, placeholder_id, {"type": "message", "text": text}, targeted=False
        )
    except Exception as error:  # reported, not raised: nothing awaits this task
        record("unflagged edit", updated=False, error=type(error).__name__)
        return
    record(
        "unflagged edit",
        updated=status in (200, 201, 202),
        status=status,
        code=code,
        seconds=round(time.monotonic() - started, 2),
    )


async def remove_later(reference: ConversationReference, message_id: str | None) -> None:
    """Deletes a private message on its own, to test the delete apart from the edit."""
    await asyncio.sleep(EDIT_SECONDS)
    if not message_id:
        record("remove", deleted=False, reason="the send returned no ID")
        return
    try:
        status, code = await targeted_call("DELETE", reference, message_id, None)
        record("remove", deleted=status in (200, 202, 204), status=status, code=code)
    except Exception as error:  # reported, not raised: nothing awaits this task
        record("remove", deleted=False, error=type(error).__name__)


async def swap_test(phase_seconds: float) -> None:
    """Runs the handover experiment's phases, then puts the transport's own renewal back."""
    try:
        await asyncio.sleep(SWAP_START_SECONDS)  # lets the command's own reply go out first
        for index, (phase, named, handoff) in enumerate(SWAP_PHASES):
            host.set_swap(phase, period=SWAP_PERIOD, name_replaced=named, handoff=handoff)
            record("swap phase", phase=phase, period=SWAP_PERIOD, named=named, handoff=handoff)
            if index == 0:
                await host.restart()
            await asyncio.sleep(phase_seconds)
    finally:
        host.set_swap("-", period=None, name_replaced=True, handoff=DEFAULT_HANDOFF)
        record("swap phase", phase="off")


async def pod_swap(count: int) -> None:
    """The probe of a handover between pods, with the one other pod the Service lists."""
    await asyncio.sleep(SWAP_START_SECONDS)  # lets the command's own reply go out first
    try:
        found = await handover.peers(HANDOVER_PEERS)
    except OSError as error:
        record("handover", role="probe", phase="not started", error=type(error).__name__)
        return
    if len(found) != 1:
        record("handover", role="probe", phase="not started", peers=len(found))
        return
    await pod_handover.probe(found[0], count, PODSWAP_PERIOD)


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
    first_done = host.answered_ago(activity.id)
    record(
        "message",
        id=activity.id,
        kind=conversation.conversation_type,
        mentioned=mentioned,
        delay_s=round(delay, 2) if delay is not None else None,
        duplicate=activity.id in seen,
        # For a second copy: how long before it the first was answered (research note, finding 14).
        **(
            {"first_done_s": None if first_done is None else round(first_done, 2)}
            if activity.id in seen
            else {}
        ),
        stopping=pod_handover.stopping,  # whether it arrived after the pod was told to stop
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
    started = time.monotonic()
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
            elif command in {"edit", "remove", "unflagged"}:
                words_ = "This will be deleted in 5 s." if command == "remove" else "Working on it…"
                private = Activity(
                    type=ActivityTypes.message, text=f"{words_} (only you can see this)"
                )
                private.with_targeted_recipient(activity.from_property)
                sent = await context.send_activity(private)
                sent_id = sent.id if sent else None
                # Whether the private send returned an ID: with none there is nothing to edit.
                record("private sent", command=command, has_id=bool(sent_id))
                reference = activity.get_conversation_reference()
                if command == "edit":
                    later = edit_later(reference, sent_id, activity.from_property)
                elif command == "remove":
                    later = remove_later(reference, sent_id)
                else:
                    later = unflagged_edit_later(reference, sent_id)
                task = asyncio.create_task(later)
                background.add(task)
                task.add_done_callback(background.discard)
            elif command == "swaptest":
                try:
                    minutes = min(max(float(words[1]), 0.5), 15.0) if len(words) > 1 else 9.0
                except ValueError:
                    minutes = 9.0
                await context.send_activity(
                    f"Swap test: {len(SWAP_PHASES)} phases of {minutes:g} min, a renewal every "
                    f"{SWAP_PERIOD:g} s."
                )
                task = asyncio.create_task(swap_test(minutes * 60))
                background.add(task)
                task.add_done_callback(background.discard)
            elif command == "podswap":
                if not HANDOVER_PEERS:
                    await context.send_activity("No handover endpoint here (HANDOVER_PEERS).")
                else:
                    try:
                        count = min(max(int(words[1]), 1), 200) if len(words) > 1 else PODSWAP_COUNT
                    except ValueError:
                        count = PODSWAP_COUNT
                    await context.send_activity(
                        f"Pod handover probe: {count} handovers between the two pods, "
                        f"{PODSWAP_PERIOD:g} s apart."
                    )
                    task = asyncio.create_task(pod_swap(count))
                    background.add(task)
                    task.add_done_callback(background.discard)
            elif command == "read":
                async with asyncio.timeout(READ_SECONDS):
                    answer = await read_chat(conversation.id)
                await context.send_activity(answer)
            else:
                await context.send_activity(
                    "I'm a test bot. Try: ping, private, slow, edit, remove, unflagged, read, "
                    "swaptest, podswap."
                )
        known = {
            "ping",
            "private",
            "slow",
            "edit",
            "remove",
            "unflagged",
            "read",
            "swaptest",
            "podswap",
        }
        # From the command's start to its reply sent: where the time before a reply goes.
        record(
            "replied",
            command=command if command in known else "help",
            seconds=round(time.monotonic() - started, 2),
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
        on_ready=lambda geo, _frame: record(
            "socket ready", region=geo, gen=host.transport.generation_of(geo), swap=host.swap.label
        ),
        # How it was lost: a silence of the whole server timeout, in which the pod didn't know the
        # connection was dead, or a close, known at once (research note, finding 13).
        on_disconnected=lambda geo, error, terminal: record(
            "socket lost",
            region=geo,
            terminal=terminal,
            **host.transport.ended(error),
            since_message_s=round(host.idle_seconds(), 1),
        ),
        on_reconnected=lambda geo: record("socket back", region=geo),
    ),
)
host.adapter.on_turn_error = on_turn_error
host.on_cancelled = lambda activity_id: record("cancelled", id=activity_id)
# Where a message missing against Graph's list went (research note, findings 15 and 16): a line
# for each connection being made, for each activity frame as it arrives, before anything handles
# it, and for each activity the copied transport refuses, which it does without a line.
host.transport.on_connecting = lambda **seen: record("connecting", **seen)
host.transport.on_arrival = lambda **seen: record("arrived", **seen)
host.transport.on_refused = lambda **seen: record("refused", **seen)
pod_handover = handover.PodHandover(host, HANDOVER_KEY, record)


def transport_warning(entry: logging.LogRecord) -> None:
    """One warning of the copied transport as a line of the bot's own: which module warned, the
    warning's fixed words and the error's type. Its arguments and the error's text are left out,
    since they can hold a connection's address or quote the service.
    """
    error = entry.exc_info[1] if entry.exc_info else None
    record(
        "transport warning",
        source=entry.name,
        error=type(error).__name__ if error is not None else None,
        what=str(entry.msg)[:80],
    )


class TransportWarnings(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        transport_warning(record)


def log_transport_warnings() -> None:
    """Lets the copied transport's warnings through as `transport warning` lines, and nowhere
    else: one of them is the only sign of an activity whose handling raised inside it.
    """
    transport_log = logging.getLogger("socket_mode")
    transport_log.setLevel(logging.WARNING)
    transport_log.propagate = False
    if not any(isinstance(handler, TransportWarnings) for handler in transport_log.handlers):
        transport_log.addHandler(TransportWarnings())


async def fetch_first_token() -> None:
    """Fetches the bot's token once, before the pod listens, connects or stands by.

    The Agents SDK builds its MSAL client on the event loop the first time a token is asked for,
    and MSAL then fetches the tenant's configuration in a blocking call with no timeout. A pod
    standing by would otherwise pay for that in the middle of another pod's stop, deaf for as long
    as it takes (research note, finding 15). Here nothing waits on the pod yet, and the line says
    how long it took. A failure is left to the connecting that follows, which reports it.
    """
    started = time.monotonic()
    error: str | None = None
    try:
        await host.bot_token()
    except Exception as failure:
        error = type(failure).__name__
    record("first token", seconds=round(time.monotonic() - started, 2), error=error)


async def start_holding_or_standing_by() -> None:
    """Decides, before the host serves, whether this pod connects or stands by (rule 2)."""
    others = await pod_handover.others(HANDOVER_PEERS)
    holding = sum(bool(other.get("holding")) for other in others)
    if not holding:
        # A first start, or an outage: nothing to be handed, so the pod connects at once.
        record("handover", role="standby", phase="skipped", peers=len(others))
        return
    host.start_parked()
    record("handover", role="standby", phase="waiting", peers=len(others), holding=holding)
    task = asyncio.create_task(pod_handover.stand_by())
    background.add(task)
    task.add_done_callback(background.discard)


async def stop_orderly(running: asyncio.Task[None]) -> None:
    """Hands the connections over, if a pod is there to take them, then ends the serving."""
    budget = max(STOP_GRACE_SECONDS - STOP_MARGIN_SECONDS, 1.0)
    try:
        if HANDOVER_PEERS:
            async with asyncio.timeout(budget):
                await pod_handover.stop(HANDOVER_PEERS, budget=budget)
    except TimeoutError:
        record("handover", step="stop", role="forced", after_s=budget)
    except Exception as error:  # the stop goes on whatever the handover did
        record("handover", step="stop", role="error", error=type(error).__name__)
    finally:
        running.cancel()


frames_counted_at = time.monotonic()


def record_frames() -> None:
    """Logs per region what the connections received since the last count: the frames, the
    service's pings included, and the longest silence between two frames on one connection.
    """
    global frames_counted_at
    now = time.monotonic()
    for region, (connections, frames, longest) in sorted(host.transport.frame_stats().items()):
        record(
            "frames",
            region=region,
            connections=connections,
            frames=frames,
            longest_s=round(longest, 1),
            seconds=round(now - frames_counted_at),
        )
    frames_counted_at = now


async def count_frames(period: float) -> None:
    while True:
        await asyncio.sleep(period)
        record_frames()


async def main() -> None:
    # Silent, as in bot.py, apart from the host's own warnings, which hold no content, and the
    # copied transport's, by their fixed words alone.
    logging.getLogger().setLevel(logging.CRITICAL)
    logging.getLogger("agents_host").setLevel(logging.WARNING)
    log_transport_warnings()
    if not await network_ok():
        raise SystemExit("Stopped before sending any credential.")
    await fetch_first_token()
    if HANDOVER_PEERS:
        # The handover's endpoint; the network policy admits the bot's own pods only. It listens
        # before the pod connects or stands by: the deployment's readiness probe is this port.
        await handover.serve(HANDOVER_KEY, pod_handover.answer)
        record("handover", role="listening", port=handover.PORT)
        await start_holding_or_standing_by()
    running = asyncio.create_task(host.serve())
    counting = asyncio.create_task(count_frames(FRAMES_SECONDS)) if FRAMES_SECONDS > 0 else None
    stopping: list[asyncio.Task[None]] = []

    def told_to_stop() -> None:
        # Kubernetes stops a pod with SIGTERM, which a container's first process ignores by
        # default. The line says when the signal came; a second signal ends the bot at once.
        if stopping:
            running.cancel()
            return
        pod_handover.stopping = True
        record("stopping")
        stopping.append(asyncio.create_task(stop_orderly(running)))

    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, told_to_stop)
    print(f"Test chats listed: {len(allowed)}. Stop with Ctrl+C.", flush=True)
    with contextlib.suppress(asyncio.CancelledError):  # the SIGTERM above
        await running
    if counting is not None:
        # One last count on the way out: a pod that lives less than a period leaves its own.
        counting.cancel()
        record_frames()
    record("stopped")


if __name__ == "__main__":
    asyncio.run(main())
