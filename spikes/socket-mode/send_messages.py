"""Spike question 5 and 8's sender: posts numbered messages to a test chat as a test user.

A person can't type fast enough for the loss test (research note, stage 2), so this script sends
for them, through Microsoft Graph, as a test user who signs in once in the browser.
It sends made-up numbers only, and only to a chat listed in TEST_CONVERSATIONS.

    uv run send_messages.py --count 300 --interval 0.5

Settings, from the environment or the `.env` at the root of the clone:

- TENANT_ID, as for the bots.
- SENDER_CLIENT_ID: the app the test user signs in through, which needs the delegated Graph
  permission ChatMessage.Send. Either an app registration used only for testing, or Microsoft's
  own "Microsoft Graph Command Line Tools" app (the one Graph PowerShell uses), if the tenant lets
  users consent to it.
- TEST_CONVERSATIONS: the chats it may send to; the first is the default.

The token stays in memory and is gone when the script ends. Every connection to Microsoft is
verified against the public CA bundle in `certifi`, never the environment's trust settings, as
PLAN.md section 10 asks. Each message sent is written to `results/sent-<time>.jsonl` with its ID,
Teams' timestamp and how long Graph took, so the IDs can be compared with what the bot logged.
"""

import argparse
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import certifi
import httpx2
import msal
import requests
from dotenv import find_dotenv, load_dotenv

GRAPH = "https://graph.microsoft.com/v1.0"
SCOPES = ["https://graph.microsoft.com/ChatMessage.Send"]
RESULTS = Path(__file__).parent / "results"
MAX_COUNT = 2000
MIN_INTERVAL = 0.2  # seconds between messages; Graph throttles faster senders anyway


def ignore_environment_trust() -> None:
    # A deployment, or a laptop's setup, can point these at a store with its own CA in it.
    for name in ("SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"):
        os.environ.pop(name, None)


def sign_in(tenant_id: str, client_id: str) -> str:
    session = requests.Session()
    session.trust_env = False  # no proxy or CA settings from the environment
    session.verify = certifi.where()
    app = msal.PublicClientApplication(
        client_id,
        authority=f"https://login.microsoftonline.com/{tenant_id}",
        http_client=session,
        token_cache=None,
    )
    # The ordinary browser sign-in (authorization code with PKCE): MSAL opens the browser and
    # takes the answer on http://localhost. Not the device-code flow, which many tenants block.
    result = (
        app.acquire_token_interactive(
            scopes=SCOPES,
            prompt="select_account",
            timeout=300,
            on_before_launching_ui=lambda **_: print("Opening the browser to sign in…", flush=True),
        )
        or {}
    )
    if "access_token" not in result:
        raise SystemExit(
            f"Sign-in failed: {result.get('error')}: {result.get('error_description')}"
        )
    return str(result["access_token"])


def send(
    client: httpx2.Client, token: str, chat: str, text: str
) -> tuple[int, dict[str, Any], float, float]:
    """Posts one message. Returns the status, the body, Graph's time, and any Retry-After."""
    started = time.monotonic()
    answer = client.post(
        f"{GRAPH}/chats/{quote(chat, safe='')}/messages",
        headers={"Authorization": f"Bearer {token}"},
        json={"body": {"contentType": "text", "content": text}},
    )
    body: dict[str, Any] = answer.json() if answer.content else {}
    try:
        retry_after = float(answer.headers.get("Retry-After", "0"))
    except ValueError:
        retry_after = 0.0
    return answer.status_code, body, round(time.monotonic() - started, 3), retry_after


def main() -> None:
    load_dotenv(find_dotenv(usecwd=True))
    allowed = [
        item.strip() for item in os.getenv("TEST_CONVERSATIONS", "").split(",") if item.strip()
    ]
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--chat", default=allowed[0] if allowed else None)
    parser.add_argument("--count", type=int, default=60)
    parser.add_argument("--interval", type=float, default=1.0, help="seconds between messages")
    parser.add_argument("--start", type=int, default=1, help="the first number sent")
    args = parser.parse_args()

    if not args.chat or args.chat not in allowed:
        raise SystemExit("The chat must be one of TEST_CONVERSATIONS.")
    if not 1 <= args.count <= MAX_COUNT:
        raise SystemExit(f"--count must be between 1 and {MAX_COUNT}.")
    if args.interval < MIN_INTERVAL:
        raise SystemExit(f"--interval must be at least {MIN_INTERVAL} s.")
    client_id = os.getenv("SENDER_CLIENT_ID", "").strip()
    if not client_id:
        raise SystemExit("Set SENDER_CLIENT_ID: the app the test user signs in through.")

    ignore_environment_trust()
    token = sign_in(os.environ["TENANT_ID"], client_id)
    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / f"sent-{datetime.now(UTC):%Y%m%dT%H%M%S}.jsonl"
    sent = failed = 0
    with (
        httpx2.Client(timeout=20, verify=certifi.where(), trust_env=False) as client,
        out.open("a") as log,
    ):
        number = args.start
        next_at = time.monotonic()
        while number < args.start + args.count:
            status, body, seconds, retry_after = send(client, token, args.chat, str(number))
            row: dict[str, object] = {"number": number, "status": status, "seconds": seconds}
            if status == 201:
                row |= {"id": body.get("id"), "created": body.get("createdDateTime")}
                sent += 1
                number += 1
            elif status == 429:
                wait = retry_after or 5.0  # Graph's Retry-After header, in seconds
                row["retry_after"] = wait
                next_at = time.monotonic() + wait  # the same number is sent again
            else:
                row["error"] = (body.get("error") or {}).get("code")
                failed += 1
                number += 1
            log.write(json.dumps(row) + "\n")
            log.flush()
            next_at += args.interval
            time.sleep(max(0.0, next_at - time.monotonic()))
    print(f"Sent {sent}, failed {failed}. IDs in {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
