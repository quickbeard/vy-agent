"""Vy's sign-in (FR-021, FR-044, R5).

The sign-in service is mocked at the HTTP layer: a stand-in adapter on Vy's own session answers
the two calls MSAL makes, so the real MSAL client runs against it and nothing leaves the machine.
"""

import asyncio
import json
import threading
from typing import Any
from urllib.parse import parse_qs, urlsplit

import certifi
import pytest
import requests
from requests.adapters import BaseAdapter

from tests.conftest import CapturedLog
from vy_agent.observability.counts import Counts
from vy_agent.observability.logging import Events
from vy_agent.outbound import sign_in as module
from vy_agent.outbound.hosts import CallGuard, RefusedCallError
from vy_agent.outbound.sign_in import (
    BOT_SCOPE,
    GRAPH_SCOPE,
    SignIn,
    SignInConnections,
    SignInError,
    SignInSession,
)

CLIENT_ID = "11111111-1111-1111-1111-111111111111"
TENANT_ID = "22222222-2222-2222-2222-222222222222"
SECRET = "made-up-secret-7d2c"
AUTHORITY = f"https://login.microsoftonline.com/{TENANT_ID}"


class SignInService(BaseAdapter):
    """The sign-in service, at the HTTP layer: the tenant's configuration, then tokens."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[str, str]] = []
        self.threads: list[str] = []
        self.timeouts: list[object] = []
        self.secrets_seen: list[str] = []
        self.issued = 0
        self.expires_in = 3600
        self.error: str | None = None
        self.wait = threading.Event()
        self.block = False

    def send(self, request: requests.PreparedRequest, **kwargs: Any) -> requests.Response:  # pyright: ignore[reportIncompatibleMethodOverride]  # the adapter's keyword arguments, taken together
        url = str(request.url)
        self.calls.append((str(request.method), urlsplit(url).path))
        self.threads.append(threading.current_thread().name)
        self.timeouts.append(kwargs.get("timeout"))
        if self.block:
            self.wait.wait(5)
        if url.endswith("/.well-known/openid-configuration"):
            body: dict[str, object] = {
                "issuer": f"{AUTHORITY}/v2.0",
                "authorization_endpoint": f"{AUTHORITY}/oauth2/v2.0/authorize",
                "token_endpoint": f"{AUTHORITY}/oauth2/v2.0/token",
                "jwks_uri": f"{AUTHORITY}/discovery/v2.0/keys",
            }
            return self._answer(request, 200, body)
        if urlsplit(url).path.endswith("/discovery/instance"):
            host = "login.microsoftonline.com"
            names = {"preferred_network": host, "preferred_cache": host, "aliases": [host]}
            return self._answer(
                request,
                200,
                {
                    "tenant_discovery_endpoint": f"{AUTHORITY}/v2.0/.well-known/openid-configuration",
                    "api-version": "1.1",
                    "metadata": [names],
                },
            )
        form = parse_qs(str(request.body))
        self.secrets_seen.extend(form.get("client_secret", []))
        if self.error:
            return self._answer(
                request,
                401,
                {"error": self.error, "error_description": f"AADSTS: {SECRET} is wrong"},
            )
        self.issued += 1
        scope = form["scope"][0]
        token = f"token-{self.issued}-for-{urlsplit(scope).hostname}"
        return self._answer(
            request,
            200,
            {"token_type": "Bearer", "expires_in": self.expires_in, "access_token": token},
        )

    @staticmethod
    def _answer(
        request: requests.PreparedRequest, status: int, body: dict[str, object]
    ) -> requests.Response:
        response = requests.Response()
        response.status_code = status
        response._content = json.dumps(body).encode()  # pyright: ignore[reportPrivateUsage]  # how a stand-in fills a response
        response.headers["Content-Type"] = "application/json"
        response.request = request
        response.url = str(request.url)
        return response

    def close(self) -> None:
        return None


class Made:
    """One sign-in with its stand-in service, a clock a test can move, and its counts."""

    def __init__(self) -> None:
        self.service = SignInService()
        self.now = [1000.0]
        self.counts = Counts(strict=True)
        guard = CallGuard(counts=self.counts, events=Events())
        self.sessions: list[SignInSession] = []

        def session() -> SignInSession:
            made = SignInSession(guard)
            made.mount("https://", self.service)
            self.sessions.append(made)
            return made

        self.sign_in = SignIn(
            client_id=CLIENT_ID,
            tenant_id=TENANT_ID,
            client_secret=SECRET,
            guard=guard,
            events=Events(),
            clock=lambda: self.now[0],
            session_factory=session,
        )


@pytest.fixture
def made() -> Made:
    return Made()


# --- the first token, and every later one


async def test_the_first_token_is_fetched_in_a_worker_thread(made: Made, log: CapturedLog) -> None:
    assert made.sign_in.state == "starting"
    await made.sign_in.start()
    assert made.sign_in.state == "ok"
    assert made.service.issued == 1
    assert all(name != threading.main_thread().name for name in made.service.threads)
    assert await made.sign_in.token(BOT_SCOPE) == "token-1-for-api.botframework.com"
    assert made.service.issued == 1
    (line,) = log.events("token")
    assert line["state"] == "fetched"
    assert [entry["state"] for entry in log.events("sign_in")] == ["ok"]


async def test_the_client_secret_goes_to_the_sign_in_service_and_into_no_log(
    made: Made, log: CapturedLog
) -> None:
    await made.sign_in.start()
    assert made.service.secrets_seen == [SECRET]
    assert SECRET not in log.text
    assert "token-1" not in log.text


async def test_a_token_for_graph_is_its_own_fetch(made: Made) -> None:
    await made.sign_in.start()
    assert await made.sign_in.token(GRAPH_SCOPE) == "token-2-for-graph.microsoft.com"
    assert await made.sign_in.token(GRAPH_SCOPE) == "token-2-for-graph.microsoft.com"
    assert await made.sign_in.token(BOT_SCOPE) == "token-1-for-api.botframework.com"
    assert made.service.issued == 2


async def test_a_scope_vy_does_not_use_is_not_fetched(made: Made) -> None:
    with pytest.raises(SignInError) as caught:
        await made.sign_in.token("https://management.azure.com/.default")
    assert caught.value.reason == "unknown_scope"
    assert made.service.calls == []


async def test_a_token_that_is_nearly_spent_is_fetched_again(made: Made) -> None:
    await made.sign_in.start()
    made.now[0] += 3600 - 61
    assert await made.sign_in.token(BOT_SCOPE) == "token-1-for-api.botframework.com"
    made.now[0] += 2
    assert await made.sign_in.token(BOT_SCOPE) == "token-2-for-api.botframework.com"


async def test_many_requests_at_once_fetch_one_token(made: Made) -> None:
    tokens = await asyncio.gather(*(made.sign_in.token(BOT_SCOPE) for _ in range(20)))
    assert set(tokens) == {"token-1-for-api.botframework.com"}
    assert made.service.issued == 1


async def test_every_call_has_a_time_limit(made: Made) -> None:
    await made.sign_in.start()
    assert made.service.timeouts
    assert all(timeout == (5.0, 8.0) for timeout in made.service.timeouts)


async def test_a_fetch_that_never_ends_fails_within_its_limit(
    made: Made, monkeypatch: pytest.MonkeyPatch, log: CapturedLog
) -> None:
    monkeypatch.setattr(module, "FETCH_SECONDS", 0.1)
    made.service.block = True
    try:
        with pytest.raises(SignInError) as caught:
            await made.sign_in.start()
    finally:
        made.service.wait.set()
    assert caught.value.reason == "timeout"
    assert made.sign_in.state == "failing"
    assert log.events("token")[0]["error"] == "timeout"


# --- failures


async def test_a_refusal_is_its_code_and_never_its_text(made: Made, log: CapturedLog) -> None:
    made.service.error = "invalid_client"
    with pytest.raises(SignInError) as caught:
        await made.sign_in.start()
    assert caught.value.reason == "invalid_client"
    assert made.sign_in.state == "failing"
    (line,) = log.events("token")
    assert (line["state"], line["error"], line["level"]) == ("failed", "invalid_client", "warning")
    assert SECRET not in log.text
    assert "AADSTS" not in log.text


async def test_a_token_in_hand_outlasts_a_failed_renewal(made: Made, log: CapturedLog) -> None:
    await made.sign_in.start()
    made.service.error = "temporarily_unavailable"
    made.now[0] += 3600 - 600
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 3:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await made.sign_in.keep_fresh(sleep)
    assert sleeps[:2] == [0.0, 30.0]
    assert made.sign_in.state == "failing"
    assert await made.sign_in.token(BOT_SCOPE) == "token-1-for-api.botframework.com"
    assert [entry["state"] for entry in log.events("sign_in")] == ["ok", "failing"]


# --- renewal ahead of expiry


async def test_a_token_is_renewed_ten_minutes_before_it_expires(made: Made) -> None:
    await made.sign_in.start()
    await made.sign_in.token(GRAPH_SCOPE)
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 2:
            raise asyncio.CancelledError
        made.now[0] += seconds

    with pytest.raises(asyncio.CancelledError):
        await made.sign_in.keep_fresh(sleep)
    assert sleeps[0] == 3000.0
    assert made.service.issued == 4
    assert await made.sign_in.token(BOT_SCOPE) == "token-3-for-api.botframework.com"
    assert await made.sign_in.token(GRAPH_SCOPE) == "token-4-for-graph.microsoft.com"
    assert sleeps[1] == 3000.0


@pytest.mark.parametrize(("lifetime", "pause"), [(600, 300.0), (300, 150.0), (90, 60.0)])
async def test_a_short_lived_token_is_renewed_with_a_pause_between_fetches(
    made: Made, lifetime: int, pause: float
) -> None:
    # A tenant may give tokens that last ten minutes. Renewed a fixed ten minutes ahead, such a
    # token is due the moment it arrives, and Vy would fetch without a pause.
    made.service.expires_in = lifetime
    await made.sign_in.start()
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 3:
            raise asyncio.CancelledError
        made.now[0] += seconds

    with pytest.raises(asyncio.CancelledError):
        await made.sign_in.keep_fresh(sleep)
    assert sleeps == [pause, pause, pause]
    assert made.service.issued == 3


async def test_a_held_token_is_not_in_what_the_sign_in_shows_of_itself(made: Made) -> None:
    await made.sign_in.start()
    assert await made.sign_in.token(BOT_SCOPE) == "token-1-for-api.botframework.com"
    assert "token-1" not in repr(vars(made.sign_in))


async def test_with_no_token_yet_renewal_waits_and_tries_again(made: Made) -> None:
    assert made.sign_in._renew_in() == 30.0  # pyright: ignore[reportPrivateUsage]  # the wait under test


# --- the session MSAL is given


def _session() -> tuple[SignInSession, Counts]:
    counts = Counts(strict=True)
    return SignInSession(CallGuard(counts=counts, events=Events())), counts


def test_the_session_ignores_the_environments_trust_and_proxy_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", "/nonexistent/ca.pem")
    monkeypatch.setenv("CURL_CA_BUNDLE", "/nonexistent/ca.pem")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example.test:3128")
    session, _ = _session()
    merged = session.merge_environment_settings(f"{AUTHORITY}/v2.0", {}, None, None, None)
    assert session.trust_env is False
    assert merged["verify"] == certifi.where()
    assert not merged["proxies"]


def test_the_session_speaks_https_only() -> None:
    session, _ = _session()
    assert list(session.adapters) == ["https://"]
    with pytest.raises(RefusedCallError):
        session.get("http://169.254.169.254/latest/meta-data")


@pytest.mark.parametrize(
    "url",
    [
        "https://graph.microsoft.com/v1.0/me",
        "https://login.microsoftonline.com.example.test/token",
        "https://sign-in.example.test/token",
    ],
)
def test_the_session_calls_the_sign_in_host_and_no_other(url: str) -> None:
    session, counts = _session()
    with pytest.raises(RefusedCallError):
        session.post(url, data={"client_secret": SECRET})
    assert counts.value("refused_calls") == 1


def test_the_session_follows_no_redirect() -> None:
    session, _ = _session()
    seen: list[dict[str, Any]] = []

    class Redirecting(BaseAdapter):
        def send(self, request: requests.PreparedRequest, **kwargs: Any) -> requests.Response:  # pyright: ignore[reportIncompatibleMethodOverride]  # the adapter's keyword arguments, taken together
            seen.append(kwargs)
            response = requests.Response()
            response.status_code = 302
            response.headers["Location"] = "https://sign-in.example.test/elsewhere"
            response.request = request
            response.url = str(request.url)
            return response

        def close(self) -> None:
            return None

    session.mount("https://", Redirecting())
    response = session.get(
        f"{AUTHORITY}/v2.0/.well-known/openid-configuration", allow_redirects=True
    )
    assert response.status_code == 302
    assert len(seen) == 1


async def test_no_connection_is_left_open_between_fetches(made: Made) -> None:
    closed: list[bool] = []
    (session,) = made.sessions
    original = session.close

    def close() -> None:
        closed.append(True)
        original()

    session.close = close  # pyright: ignore[reportAttributeAccessIssue]  # watched for the test
    await made.sign_in.start()
    await made.sign_in.token(GRAPH_SCOPE)
    assert len(closed) == 2


# --- what the Agents SDK is given


async def test_the_sdk_asks_vy_for_its_tokens(made: Made) -> None:
    connections = SignInConnections(made.sign_in)
    provider = connections.get_default_connection()
    assert connections.get_connection("anything") is provider
    assert connections.get_token_provider(None, "https://smba.trafficmanager.net/") is provider  # pyright: ignore[reportArgumentType]  # the SDK passes its claims
    assert connections.get_token_provider_from_activity(None, None) is provider  # pyright: ignore[reportArgumentType]  # the SDK passes its claims
    token = await provider.get_access_token("https://api.botframework.com", [BOT_SCOPE])
    assert token == "token-1-for-api.botframework.com"
    by_resource = await provider.get_access_token("https://api.botframework.com/", [])
    assert by_resource == token
    configuration = connections.get_default_connection_configuration()
    assert (configuration.CLIENT_ID, configuration.TENANT_ID) == (CLIENT_ID, TENANT_ID)
    with pytest.raises(NotImplementedError):
        provider.get_token_credential()


async def test_the_sdk_can_not_get_a_token_for_another_audience(made: Made) -> None:
    provider = SignInConnections(made.sign_in).get_default_connection()
    with pytest.raises(SignInError):
        await provider.get_access_token("https://vault.azure.net", [])
    assert made.service.calls == []


# --- the first fetch takes its turn, and a fetch that ran out of time is left behind


async def test_the_first_fetch_and_a_request_at_the_same_moment_fetch_one_token(made: Made) -> None:
    await asyncio.gather(made.sign_in.start(), made.sign_in.token(BOT_SCOPE))
    assert made.service.issued == 1


async def test_a_fetch_that_ran_out_of_time_shares_nothing_with_the_next(
    made: Made, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "FETCH_SECONDS", 0.1)
    made.service.block = True
    with pytest.raises(SignInError):
        await made.sign_in.start()
    # The first fetch's thread is still inside its call, on the first session.
    assert len(made.sessions) == 2
    closed: list[str] = []
    for name, session in zip(("first", "second"), made.sessions, strict=True):
        original = session.close

        def close(name: str = name, original: Any = original) -> None:
            closed.append(name)
            original()

        session.close = close  # pyright: ignore[reportAttributeAccessIssue]  # watched for the test
    made.service.block = False
    monkeypatch.setattr(module, "FETCH_SECONDS", 20.0)
    token = await made.sign_in.token(BOT_SCOPE)
    assert token.endswith("for-api.botframework.com")
    made.service.wait.set()
    for _ in range(100):
        if "first" in closed:
            break
        await asyncio.sleep(0.01)
    # Each fetch closed its own session, and neither the other's.
    assert sorted(closed) == ["first", "second"]
    assert made.sign_in.state == "ok"
