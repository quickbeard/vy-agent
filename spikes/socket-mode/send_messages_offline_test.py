"""Runs the sender with a faked sign-in and a faked Graph. Nothing leaves the machine.

uv run send_messages_offline_test.py
"""

import json
import os
import sys
import tempfile
from pathlib import Path

os.environ |= {
    "TENANT_ID": "tenant-a",
    "SENDER_CLIENT_ID": "00000000-0000-0000-0000-00000000000b",
    "TEST_CONVERSATIONS": "19:listed@thread.v2",
    "REQUESTS_CA_BUNDLE": "/somewhere/with/its/own/ca.pem",
}

import certifi
import httpx2
import send_messages

send_messages.RESULTS = Path(tempfile.mkdtemp())
posts: list[tuple[str, str]] = []
throttled_once = False


class FakeApp:
    """Stands in for MSAL's public client, which would fetch the tenant's metadata at once."""

    def __init__(self, client_id: str, *, authority: str, http_client: object, **_: object) -> None:
        assert client_id == os.environ["SENDER_CLIENT_ID"], client_id
        assert authority == "https://login.microsoftonline.com/tenant-a", authority
        # Sign-in ignores the environment's proxy and CA settings, and trusts certifi's bundle.
        assert getattr(http_client, "trust_env", True) is False, http_client
        assert getattr(http_client, "verify", None) == certifi.where(), http_client

    def acquire_token_interactive(self, *, scopes: list[str], **_: object) -> dict[str, object]:
        # The browser sign-in, never the device-code flow (which a tenant may block).
        assert scopes == ["https://graph.microsoft.com/ChatMessage.Send"], scopes
        return {"access_token": "fake-token"}

    def initiate_device_flow(self, **_: object) -> None:
        raise AssertionError("the device-code flow was used")


def fake_send(_: httpx2.Client, request: httpx2.Request, **__: object) -> httpx2.Response:
    global throttled_once
    text = json.loads(request.content)["body"]["content"]
    posts.append((str(request.url), text))
    if text == "2" and not throttled_once:
        throttled_once = True
        return httpx2.Response(
            429, headers={"Retry-After": "0.01"}, json={"error": {}}, request=request
        )
    return httpx2.Response(
        201, json={"id": f"id-{text}", "createdDateTime": "2026-12-18T00:00:00Z"}, request=request
    )


def run(*argv: str) -> str | None:
    sys.argv = ["send_messages.py", *argv]
    try:
        send_messages.main()
    except SystemExit as stop:
        return str(stop)
    return None


send_messages.msal.PublicClientApplication = FakeApp  # type: ignore[misc, assignment]
httpx2.Client.send = fake_send  # type: ignore[method-assign]

assert "TEST_CONVERSATIONS" in (run("--chat", "19:other@thread.v2") or ""), (
    "sent to an unlisted chat"
)
assert "--interval" in (run("--interval", "0.05") or ""), "sent faster than allowed"
assert "--count" in (run("--count", "5000") or ""), "sent more than allowed"
assert posts == [], posts

assert run("--count", "3", "--interval", "0.2") is None
assert [text for _, text in posts] == ["1", "2", "2", "3"], posts  # 2 again after the 429
assert all("/chats/19%3Alisted%40thread.v2/messages" in url for url, _ in posts), posts
assert "REQUESTS_CA_BUNDLE" not in os.environ, "the environment's trust settings were kept"

rows = [
    json.loads(line)
    for path in send_messages.RESULTS.iterdir()
    for line in path.read_text().splitlines()
]
assert [(row["number"], row["status"]) for row in rows] == [
    (1, 201),
    (2, 429),
    (2, 201),
    (3, 201),
], rows
assert rows[-1]["id"] == "id-3" and "created" in rows[-1], rows
assert "fake-token" not in json.dumps(rows), "the token was written"
print("All checks passed.")
