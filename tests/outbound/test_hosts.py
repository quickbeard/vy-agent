"""The binding of each outbound client to its hosts and its tokens (FR-019, SC-016, R6)."""

import pytest

from tests.conftest import CapturedLog
from vy_agent.observability.counts import Counts
from vy_agent.observability.logging import Events
from vy_agent.outbound.hosts import (
    GRAPH,
    NEGOTIATE,
    SIGN_IN,
    SIGNALR,
    CallGuard,
    HostSet,
    RefusedCallError,
    Token,
    reply_hosts,
)
from vy_agent.settings import Settings

REPLY = "https://smba.trafficmanager.net/teams/"
MARKER = "marker-91ab"


def _settings(monkeypatch: pytest.MonkeyPatch, **env: str) -> Settings:
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return Settings(_env_file=None)  # pyright: ignore[reportCallIssue]  # pydantic-settings' own argument


def _guard() -> tuple[CallGuard, Counts, list[float]]:
    counts = Counts(strict=True)
    now = [0.0]
    return CallGuard(counts=counts, events=Events(), clock=lambda: now[0]), counts, now


@pytest.fixture
def production_reply(monkeypatch: pytest.MonkeyPatch) -> HostSet:
    return reply_hosts(
        _settings(monkeypatch, VY_CLIENT_ID="id", VY_TENANT_ID="t", VY_CLIENT_SECRET="s")
    )


# --- each client's hosts


@pytest.mark.parametrize(
    ("hosts", "host"),
    [
        (SIGN_IN, "login.microsoftonline.com"),
        (GRAPH, "graph.microsoft.com"),
        (GRAPH, "GRAPH.microsoft.com"),
        (NEGOTIATE, "amer.botapi.skype.com"),
        (NEGOTIATE, "emea.botapi.skype.com"),
        (NEGOTIATE, "apac.botapi.skype.com"),
        (SIGNALR, "vy-emea-01.service.signalr.net"),
    ],
)
def test_a_client_may_call_its_own_hosts(hosts: HostSet, host: str) -> None:
    guard, counts, _ = _guard()
    guard.check(hosts, host)
    assert counts.snapshot() == {}


@pytest.mark.parametrize(
    ("hosts", "host"),
    [
        (SIGN_IN, "graph.microsoft.com"),
        (SIGN_IN, "login.microsoftonline.com.example.test"),
        (GRAPH, "graph.microsoft.com.example.test"),
        (GRAPH, "evilgraph.microsoft.com"),
        (NEGOTIATE, "mars.botapi.skype.com"),
        (NEGOTIATE, "botapi.skype.com"),
        (NEGOTIATE, "vy.service.signalr.net"),
        (SIGNALR, "service.signalr.net"),
        (SIGNALR, ".service.signalr.net"),
        (SIGNALR, "service.signalr.net.example.test"),
        (SIGNALR, "amer.botapi.skype.com"),
        (GRAPH, ""),
        (GRAPH, None),
    ],
)
def test_a_call_outside_a_clients_hosts_is_refused_and_counted(
    hosts: HostSet, host: str | None
) -> None:
    guard, counts, _ = _guard()
    with pytest.raises(RefusedCallError):
        guard.check(hosts, host)
    assert counts.value("refused_calls") == 1


# --- each token only to its own host


@pytest.mark.parametrize(
    ("hosts", "host", "token"),
    [
        (SIGN_IN, "login.microsoftonline.com", Token.CLIENT_SECRET),
        (GRAPH, "graph.microsoft.com", Token.GRAPH),
        (NEGOTIATE, "emea.botapi.skype.com", Token.BOT),
        (SIGNALR, "vy.service.signalr.net", Token.SOCKET_ACCESS),
    ],
)
def test_a_token_goes_to_the_host_it_was_issued_for(
    hosts: HostSet, host: str, token: Token
) -> None:
    guard, counts, _ = _guard()
    guard.check(hosts, host, token)
    assert counts.snapshot() == {}


@pytest.mark.parametrize(
    ("hosts", "host", "token"),
    [
        (SIGNALR, "vy.service.signalr.net", Token.BOT),
        (GRAPH, "graph.microsoft.com", Token.BOT),
        (NEGOTIATE, "emea.botapi.skype.com", Token.GRAPH),
        (NEGOTIATE, "emea.botapi.skype.com", Token.SOCKET_ACCESS),
        (SIGN_IN, "login.microsoftonline.com", Token.BOT),
        (GRAPH, "graph.microsoft.com", Token.CLIENT_SECRET),
    ],
)
def test_a_token_is_never_sent_to_another_clients_host(
    hosts: HostSet, host: str, token: Token
) -> None:
    guard, counts, _ = _guard()
    with pytest.raises(RefusedCallError):
        guard.check(hosts, host, token)
    assert counts.value("refused_calls") == 1


def test_the_bot_token_goes_to_the_reply_hosts(production_reply: HostSet) -> None:
    guard, _, _ = _guard()
    guard.check(production_reply, "smba.trafficmanager.net", Token.BOT)


def test_in_the_local_mode_no_token_goes_to_a_reply_host(monkeypatch: pytest.MonkeyPatch) -> None:
    guard, _, _ = _guard()
    local = reply_hosts(_settings(monkeypatch))
    guard.check(local, "localhost")
    with pytest.raises(RefusedCallError):
        guard.check(local, "localhost", Token.BOT)
    with pytest.raises(RefusedCallError):
        guard.check(local, "smba.trafficmanager.net")


# --- a refused host is named, in a set form, once an hour


def test_a_refused_host_is_named_once_an_hour(log: CapturedLog) -> None:
    guard, counts, now = _guard()
    for _ in range(3):
        with pytest.raises(RefusedCallError):
            guard.check(GRAPH, "Reply.Example.Test")
    assert counts.value("refused_calls") == 3
    assert [line["host"] for line in log.events("refused_call")] == ["reply.example.test"]
    now[0] = 3600.0
    with pytest.raises(RefusedCallError):
        guard.check(GRAPH, "reply.example.test")
    assert len(log.events("refused_call")) == 2


def test_a_refused_host_that_is_not_a_name_is_counted_and_not_named(log: CapturedLog) -> None:
    guard, counts, _ = _guard()
    for host in (f"host with {MARKER}", "a" * 300, "x_y.example.test", ""):
        with pytest.raises(RefusedCallError) as caught:
            guard.check(GRAPH, host)
        assert MARKER not in str(caught.value)
    assert counts.value("refused_calls") == 4
    assert log.text == ""


def test_the_table_of_named_hosts_is_bounded(log: CapturedLog) -> None:
    guard, _, _ = _guard()
    for number in range(300):
        with pytest.raises(RefusedCallError):
            guard.check(GRAPH, f"host{number}.example.test")
    assert len(guard._named) == 256  # pyright: ignore[reportPrivateUsage]  # the bound under test
    assert len(log.events("refused_call")) == 300


# --- the reply address of an activity


def test_a_reply_address_on_the_list_passes(production_reply: HostSet) -> None:
    guard, counts, _ = _guard()
    for address in (
        REPLY,
        "https://SMBA.trafficmanager.net/emea/",
        "https://smba.trafficmanager.net:443/",
    ):
        host = guard.reply_address(address, production_reply, local_mode=False)
        assert host == "smba.trafficmanager.net"
    assert counts.snapshot() == {}


@pytest.mark.parametrize(
    "address",
    [
        "http://smba.trafficmanager.net/teams/",
        "https://smba.trafficmanager.net:8443/teams/",
        "https://user@smba.trafficmanager.net/teams/",
        "https://user:pw@smba.trafficmanager.net/teams/",
        "https://smba.trafficmanager.net@reply.example.test/teams/",
        "https://smba.trafficmanager.net.example.test/teams/",
        "https://reply.example.test/smba.trafficmanager.net",
        "https://localhost/teams/",
        "https://smba.trafficmanager.net:port/",
        "https://smba.trafficmanager.net/teams/?to=made-up",
        "https://smba.trafficmanager.net/teams/#made-up",
        "https://smba.trafficmanager.net?",
        "https://smba.trafficmanager.net/#",
        "smba.trafficmanager.net",
        "",
        None,
    ],
)
def test_a_reply_address_that_only_looks_right_is_refused(
    production_reply: HostSet, address: str | None
) -> None:
    guard, counts, _ = _guard()
    with pytest.raises(RefusedCallError):
        guard.reply_address(address, production_reply, local_mode=False)
    assert counts.value("refused_calls") == 1


def test_a_refused_reply_host_is_named_so_an_operator_can_add_it(
    production_reply: HostSet, log: CapturedLog
) -> None:
    guard, _, _ = _guard()
    with pytest.raises(RefusedCallError):
        guard.reply_address(
            "https://smba.infra.example.test/teams/", production_reply, local_mode=False
        )
    assert log.events("refused_call")[0]["host"] == "smba.infra.example.test"


def test_in_the_local_mode_only_loopback_is_a_reply_host(monkeypatch: pytest.MonkeyPatch) -> None:
    guard, _, _ = _guard()
    local = reply_hosts(_settings(monkeypatch))
    assert guard.reply_address("http://localhost:56150/", local, local_mode=True) == "localhost"
    assert guard.reply_address("http://127.0.0.1:56150/v3", local, local_mode=True) == "127.0.0.1"
    for address in (
        REPLY,
        "http://reply.example.test:56150/",
        "ftp://localhost/",
        "http://localhost:56150/?to=made-up",
        "http://localhost:56150/#made-up",
    ):
        with pytest.raises(RefusedCallError):
            guard.reply_address(address, local, local_mode=True)
