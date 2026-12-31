"""The messaging endpoint in the local mode (FR-001 to FR-003, FR-018, FR-037, R8;
contracts/http.md)."""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any, cast

import httpx
import pytest

from tests.conftest import CapturedLog
from tests.standins.pod import RunningPod, made_up_settings, running_pod, until
from tests.standins.reply_service import serve_replies
from tests.teams.made_up import GROUP_CHAT, group_message, other_activity
from vy_agent.app import App
from vy_agent.core.inbound import Admission, Inbound, Outcome, Request
from vy_agent.core.ports import Replier
from vy_agent.delivery.http.messaging import ROUTE, messaging_app
from vy_agent.teams.inbound import NotAnActivityError
from vy_agent.teams.turn import Teams, Turn


@pytest.fixture
async def pod(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[RunningPod]:
    async with (
        serve_replies() as service,
        running_pod(made_up_settings(monkeypatch), service) as pod,
    ):
        yield pod


async def test_an_activity_is_acknowledged_with_202_and_no_body(pod: RunningPod) -> None:
    answer = await pod.post(group_message("echo hello"))
    assert (answer.status_code, answer.content) == (202, b"")
    await pod.settled()
    assert pod.replies == ["hello"]


async def test_an_activity_is_acknowledged_before_it_is_handled(pod: RunningPod) -> None:
    started, finish = asyncio.Event(), asyncio.Event()

    async def slow(request: Request, replier: Replier) -> None:
        started.set()
        await finish.wait()
        await replier.send("done")

    pod.app.registry.register("slow", slow)
    answer = await pod.post(group_message("slow"))
    # The answer is here, and the handler has not finished: it may not even have begun.
    assert answer.status_code == 202
    assert pod.replies == []
    await started.wait()
    assert len(pod.app.inflight) == 1
    assert [entry.activity_id for entry in pod.app.inflight.entries()] == ["1798150291475"]
    finish.set()
    await pod.settled()
    assert pod.replies == ["done"]


async def test_a_message_that_is_not_addressed_is_acknowledged_all_the_same(
    pod: RunningPod,
) -> None:
    assert await pod.send(group_message("lunch at noon?", mention=False)) == 202
    assert pod.replies == []


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"made-up-marker, and not JSON",
        b'"made-up-marker"',
        b"[1, 2, 3]",
        b"\xff\xfe\xfd",
        b"[" * 100_000,
        b'{"text": "made-up-marker, and no type"}',
        b'{"type": "message", "text": "made-up-marker, and no conversation"}',
        b'{"type": "message", "conversation": {}}',
    ],
)
async def test_a_body_that_is_not_an_activity_gets_400_and_nothing_of_itself(
    content: bytes, pod: RunningPod, log: CapturedLog
) -> None:
    answer = await pod._client.post(  # pyright: ignore[reportPrivateUsage]  # a body no activity has
        ROUTE, content=content, headers={"Content-Type": "application/json"}
    )
    assert (answer.status_code, answer.content) == (400, b"")
    assert pod.app.counts.value("rejected", reason="not_an_activity") == 1
    assert pod.app.counts.total("activities") == 0
    assert len(pod.app.inflight) == 0
    assert "made-up-marker" not in log.text


def _echo(pod: RunningPod, text: str) -> bytes:
    """One addressed message as the bytes of a request, with the stand-in as its reply address."""
    assert pod.service is not None
    return json.dumps({**group_message(f"echo {text}"), "serviceUrl": pod.service.url}).encode()


@pytest.mark.parametrize(
    "content_type",
    [
        None,
        "text/plain",
        "text/plain; charset=utf-8",
        "application/x-www-form-urlencoded",
        "multipart/form-data; boundary=made-up",
        "application/jsonx",
        "text/plain; application/json",
        "application/json, text/plain",
    ],
)
async def test_a_body_that_is_not_sent_as_json_gets_415_and_is_not_handled(
    content_type: str | None, pod: RunningPod, log: CapturedLog
) -> None:
    # A page in a browser can post these to another site without asking it first. JSON it
    # can't, and Teams sends nothing else (contracts/http.md).
    headers = {} if content_type is None else {"Content-Type": content_type}
    answer = await pod._client.post(  # pyright: ignore[reportPrivateUsage]  # a content type no activity has
        ROUTE, content=_echo(pod, "made-up-marker"), headers=headers
    )
    assert (answer.status_code, answer.content) == (415, b"")
    assert pod.app.counts.snapshot() == {"rejected{reason=not_an_activity}": 1}
    assert len(pod.app.inflight) == 0
    assert pod.replies == []
    assert "made-up-marker" not in log.text


@pytest.mark.parametrize(
    "content_type",
    ["application/json; charset=utf-8", "Application/JSON", "application/json ; charset=utf-8"],
)
async def test_json_is_json_whatever_its_case_and_its_parameters(
    content_type: str, pod: RunningPod
) -> None:
    answer = await pod._client.post(  # pyright: ignore[reportPrivateUsage]  # the header is the test's
        ROUTE, content=_echo(pod, "hello"), headers={"Content-Type": content_type}
    )
    assert answer.status_code == 202
    await until(lambda: pod.replies == ["hello"])


@pytest.mark.parametrize(
    "host",
    [
        "made-up-page.example.test",
        "made-up-page.example.test:3978",
        "localhost.example.test",
        "127.0.0.1.example.test",
        "10.0.0.1",
        "made-up-page.example.test@localhost",
        "localhost/made-up-page.example.test",
        "[::1",
        "",
    ],
)
async def test_in_the_local_mode_a_request_addressed_to_another_name_is_refused(
    host: str, pod: RunningPod, log: CapturedLog
) -> None:
    # A page whose name is pointed at this machine reaches the endpoint as its own site, and
    # may then send JSON. The name it was reached by is still the page's (FR-018).
    answer = await pod._client.post(  # pyright: ignore[reportPrivateUsage]  # a name no developer's tool uses
        ROUTE,
        content=_echo(pod, "made-up-marker"),
        headers={"Content-Type": "application/json", "Host": host},
    )
    assert (answer.status_code, answer.content) == (421, b"")
    assert pod.app.counts.snapshot() == {"rejected{reason=not_an_activity}": 1}
    assert len(pod.app.inflight) == 0
    assert pod.replies == []
    assert "made-up-marker" not in log.text
    assert "example.test" not in log.text


@pytest.mark.parametrize("host", ["localhost", "LOCALHOST:3978", "127.0.0.1:3978", "[::1]:3978"])
async def test_in_the_local_mode_this_machines_own_names_are_taken(
    host: str, pod: RunningPod
) -> None:
    answer = await pod._client.post(  # pyright: ignore[reportPrivateUsage]  # the header is the test's
        ROUTE,
        content=_echo(pod, "hello"),
        headers={"Content-Type": "application/json", "Host": host},
    )
    assert answer.status_code == 202
    await until(lambda: pod.replies == ["hello"])


async def test_with_credentials_the_name_is_the_deployments_and_is_not_checked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Behind an ingress the name is whatever the deployment chose. There the token is the check.
    app = App(made_up_settings(monkeypatch))
    teams = Teams(handling=app.handling, clients=app.clients, app_id="")
    endpoint = messaging_app(
        teams=teams, inflight=app.inflight, counts=app.counts, loopback_only=False
    )
    transport = httpx.ASGITransport(app=endpoint)
    async with httpx.AsyncClient(transport=transport, base_url="http://vy.example.test") as client:
        answer = await client.post(ROUTE, json=group_message("lunch at noon?", mention=False))
    assert answer.status_code == 202
    await until(lambda: not len(app.inflight))
    await app.clients.close()


async def test_an_invoke_is_answered_as_not_implemented_and_counted_by_type(
    pod: RunningPod, log: CapturedLog
) -> None:
    answer = await pod.post(other_activity("invoke"))
    assert (answer.status_code, answer.content) == (501, b"")
    await pod.settled()
    assert pod.app.counts.value("activities", type="invoke", admission="admitted") == 1
    assert pod.app.counts.value("dropped", reason="not_a_message", type="invoke") == 1
    assert pod.replies == []
    # An invoke's value is content: it is in no line.
    assert "nobody may log" not in log.text


async def test_an_activity_with_no_reply_address_is_acknowledged_like_any_other(
    pod: RunningPod,
) -> None:
    # 400 is for what is not an activity. This is one: it has a type and a conversation.
    body = group_message("lunch at noon?", mention=False)
    del body["serviceUrl"]
    answer = await pod._client.post(ROUTE, json=body)  # pyright: ignore[reportPrivateUsage]  # a body with no reply address
    assert answer.status_code == 202
    invoke = other_activity("invoke")
    del invoke["serviceUrl"]
    answer = await pod._client.post(ROUTE, json=invoke)  # pyright: ignore[reportPrivateUsage]  # a body with no reply address
    assert answer.status_code == 501
    await until(lambda: pod.app.counts.total("dropped") == 2)
    assert pod.app.counts.total("rejected") == 0
    assert pod.app.counts.total("activities") == 2


@pytest.mark.parametrize("kind", ["conversationUpdate", "installationUpdate", "messageReaction"])
async def test_an_activity_that_is_not_a_message_is_acknowledged_and_counted_by_type(
    kind: str, pod: RunningPod
) -> None:
    assert await pod.send(other_activity(kind)) == 202
    assert pod.app.counts.value("activities", type=kind, admission="admitted") == 1
    assert pod.app.counts.value("dropped", reason="not_a_message", type=kind) == 1
    assert pod.replies == []


@pytest.mark.parametrize(
    ("method", "path", "status"),
    [
        ("GET", ROUTE, 405),
        ("PUT", ROUTE, 405),
        ("DELETE", ROUTE, 405),
        ("POST", "/", 404),
        ("POST", "/api/messages/", 404),
        ("POST", "/api/messages/extra", 404),
        ("GET", "/livez", 404),
        ("GET", "/readyz", 404),
        ("GET", "/docs", 404),
        ("GET", "/openapi.json", 404),
    ],
)
async def test_there_is_one_route_and_one_method_and_no_other(
    method: str, path: str, status: int, pod: RunningPod
) -> None:
    answer = await pod._client.request(method, path, json=group_message())  # pyright: ignore[reportPrivateUsage]  # another route
    assert (answer.status_code, answer.content) == (status, b"")
    assert pod.app.counts.snapshot() == {}


async def test_the_request_line_has_the_times_the_path_measured(
    pod: RunningPod, log: CapturedLog
) -> None:
    await pod.send(group_message("echo hello"))
    (line,) = log.events("request")
    assert (line["outcome"], line["command"], line["conversation"]) == (
        "handled",
        "echo",
        GROUP_CHAT,
    )
    ack, reply = line["ack_ms"], line["reply_ms"]
    assert isinstance(ack, int)
    assert isinstance(reply, int)
    assert 0 <= ack <= reply < 5000
    # The made-up message's timestamp is long past, so the delay is whatever it is: a number.
    assert isinstance(line["delay_ms"], int)


async def test_the_endpoint_says_it_is_serving_and_stops_saying_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with running_pod(made_up_settings(monkeypatch)) as pod:
        readiness = pod.app.delivery.readiness()
        assert readiness.ready
        assert readiness.states == {"delivery": "http", "role": "serving"}
    readiness = pod.app.delivery.readiness()
    assert not readiness.ready
    assert readiness.states == {"delivery": "http", "role": "stopping"}


# --- an activity that `admit` does not admit: phase 4 builds the checks, the answers are here


class _Refusing:
    """A stand-in for the order of checks whose `admit` gives one answer to everything."""

    def __init__(self, admission: Admission) -> None:
        self.admission = admission

    def admit(self, inbound: Inbound) -> Admission:
        return self.admission

    async def handle(self, inbound: Inbound, replier: Replier) -> Outcome:
        raise AssertionError("an activity that was not admitted is never handled")


@pytest.mark.parametrize(
    ("admission", "status"),
    [
        (Admission.OTHER_TENANT, 403),
        (Admission.NO_TENANT, 403),
        # A conversation that is not listed is dropped with no reply, and acknowledged like
        # any activity that is not refused (contracts/commands.md).
        (Admission.UNLISTED, 202),
    ],
)
async def test_an_activity_that_is_not_admitted_is_answered_and_goes_no_further(
    admission: Admission, status: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = App(made_up_settings(monkeypatch))
    teams = Teams(handling=_Refusing(admission), clients=app.clients, app_id="")
    endpoint = messaging_app(
        teams=teams, inflight=app.inflight, counts=app.counts, loopback_only=False
    )
    transport = httpx.ASGITransport(app=endpoint)
    async with httpx.AsyncClient(transport=transport, base_url="http://vy.test") as client:
        answer = await client.post(ROUTE, json=group_message("echo hello"))
    assert (answer.status_code, answer.content) == (status, b"")
    assert len(app.inflight) == 0
    await app.clients.close()


async def test_an_activity_the_turn_function_refuses_before_admit_gets_400(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Refusing:
        def turn(self, activity: object, **more: object) -> Turn:
            raise NotAnActivityError

    app = App(made_up_settings(monkeypatch))
    endpoint = messaging_app(
        teams=cast(Teams, Refusing()),
        inflight=app.inflight,
        counts=app.counts,
        loopback_only=False,
    )
    transport = httpx.ASGITransport(app=endpoint)
    async with httpx.AsyncClient(transport=transport, base_url="http://vy.test") as client:
        answer = await client.post(ROUTE, json=group_message("echo hello"))
    assert (answer.status_code, answer.content) == (400, b"")
    assert app.counts.snapshot() == {"rejected{reason=not_an_activity}": 1}
    await app.clients.close()


async def test_a_caller_that_hangs_up_before_its_body_is_whole_is_a_count_and_no_line(
    monkeypatch: pytest.MonkeyPatch, log: CapturedLog
) -> None:
    # Before step 2 a rejection is a count and nothing else (FR-066).
    app = App(made_up_settings(monkeypatch))
    teams = Teams(handling=app.handling, clients=app.clients, app_id="")
    endpoint = messaging_app(
        teams=teams, inflight=app.inflight, counts=app.counts, loopback_only=False
    )
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": ROUTE,
        "raw_path": ROUTE.encode(),
        "query_string": b"",
        "headers": [(b"content-type", b"application/json"), (b"content-length", b"500")],
        "server": ("127.0.0.1", 3978),
        "client": ("127.0.0.1", 50000),
    }
    messages: list[dict[str, Any]] = [
        {
            "type": "http.request",
            "body": b'{"type": "message", "text": "made-up-',
            "more_body": True,
        },
        {"type": "http.disconnect"},
    ]
    received = iter(messages)
    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return next(received)

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    await endpoint(scope, receive, send)  # pyright: ignore[reportArgumentType]  # a caller made by hand
    assert app.counts.snapshot() == {"rejected{reason=not_an_activity}": 1}
    assert log.lines == []
    assert len(app.inflight) == 0
    await app.clients.close()


async def _raw(pod: RunningPod, request: bytes) -> bytes:
    """What the pod answers to bytes sent as they are, read until it closes or goes quiet."""
    reader, writer = await asyncio.open_connection("127.0.0.1", pod.app.delivery.port)
    writer.write(request)
    await writer.drain()
    try:
        async with asyncio.timeout(2):
            answer = await reader.read(4096)
    except TimeoutError:
        answer = b""
    writer.close()
    return answer


async def test_a_request_whose_head_can_not_be_read_is_the_servers_to_answer_and_is_not_counted(
    pod: RunningPod, log: CapturedLog
) -> None:
    # contracts/http.md: it never reaches Vy's route.
    head = (
        b"POST /api/messages HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: made-up-marker\r\n\r\n"
    )
    answer = await _raw(pod, head)
    assert answer.startswith(b"HTTP/1.1 400")
    assert b"made-up-marker" not in answer
    assert pod.app.counts.snapshot() == {}
    assert log.events("library_error") == []
    assert "made-up-marker" not in log.text


async def test_a_good_head_and_a_body_whose_framing_breaks_is_counted_like_a_hang_up(
    pod: RunningPod, log: CapturedLog
) -> None:
    # contracts/http.md: the server answers it itself, and the route, which had begun to read
    # the body, counts it. No line, and nothing of the request in the answer.
    request = (
        b"POST /api/messages HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n"
        b"Transfer-Encoding: chunked\r\n\r\nzz\r\nmade-up-marker\r\n"
    )
    answer = await _raw(pod, request)
    assert answer.startswith(b"HTTP/1.1 400")
    assert b"made-up-marker" not in answer
    await until(lambda: pod.app.counts.value("rejected", reason="not_an_activity") == 1)
    assert pod.app.counts.total("activities") == 0
    assert log.events("library_error") == []
    assert "made-up-marker" not in log.text
    # The pod goes on serving.
    assert await pod.send(group_message("echo hello")) == 202
    assert pod.replies == ["hello"]
