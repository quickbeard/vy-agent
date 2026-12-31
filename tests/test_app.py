"""The composition root (FR-001, FR-002, FR-074; T121: R5, R6, R18)."""

import asyncio
import os
import signal
import socket

import pytest

from tests.conftest import CapturedLog
from tests.standins.pod import BOT, NoSignIn, made_up_settings, running_pod, until
from tests.standins.reply_service import serve_replies
from tests.teams.made_up import ANALYST, PERSON, group_message
from vy_agent.app import App, NotBuiltYetError, RefusedHereError, not_built_yet, refused_here, serve
from vy_agent.core.inbound import Request
from vy_agent.core.ports import Handling, Replier, SwitchState
from vy_agent.delivery.http.messaging import HttpDelivery
from vy_agent.delivery.http.server import CantListenError
from vy_agent.guards.users import AllowedUsers, Everyone

SOMEONE_ELSE = "cccccccc-3333-4333-8333-cccccccccccc"
STAGING = {
    **BOT,
    "VY_ENVIRONMENT": "staging",
    "VY_ALLOWED_CONVERSATIONS": "19:0123456789abcdef0123456789abcdef@thread.v2",
    "VY_STATE_URL": "rediss://vy:made-up-password@store.example.test:6380/0",
}


# --- what is composed


def test_with_no_settings_the_local_mode_is_composed(monkeypatch: pytest.MonkeyPatch) -> None:
    app = App(made_up_settings(monkeypatch))
    assert app.registry.names == ("echo",)
    assert app.sign_in is None
    assert app.store.state == "local"
    assert app.role == "starting"
    assert not app.delivery.readiness().ready
    # Development with no decline file: the switch is off, and there is none to read.
    switch = app.handling._switch  # pyright: ignore[reportPrivateUsage]  # the wiring under test
    assert (switch.state(), switch.declining()) == (SwitchState.NONE, False)


def test_as_production_the_diagnostic_commands_do_not_exist(
    monkeypatch: pytest.MonkeyPatch, tmp_path: object
) -> None:
    production = {
        **STAGING,
        "VY_ENVIRONMENT": "production",
        "VY_ALLOWED_CONVERSATIONS": "",
        "VY_DECLINE_FILE": str(tmp_path),
    }
    settings = made_up_settings(monkeypatch, **production)
    app = App(settings, sign_in=NoSignIn())  # pyright: ignore[reportArgumentType]  # a stand-in
    assert app.registry.names == ()
    assert app.store.state == "ok"


def test_the_check_of_users_is_the_profiles(
    monkeypatch: pytest.MonkeyPatch, tmp_path: object
) -> None:
    def users(**env: str) -> object:
        settings = made_up_settings(monkeypatch, **env)
        app = App(settings, sign_in=NoSignIn())  # pyright: ignore[reportArgumentType]  # a stand-in
        return app.handling._users  # pyright: ignore[reportPrivateUsage]  # the wiring under test

    file = {"VY_DECLINE_FILE": str(tmp_path)}
    assert isinstance(users(), Everyone)
    assert isinstance(users(VY_PROFILE="investigator"), Everyone)  # the local mode
    assert isinstance(users(**STAGING, **file), Everyone)
    listed = users(**STAGING, **file, VY_PROFILE="investigator", VY_AGENT_ALLOWED_USERS=ANALYST)
    assert isinstance(listed, AllowedUsers)
    assert listed.allows(ANALYST)
    assert not listed.allows(SOMEONE_ELSE)


async def test_the_investigator_refuses_a_sender_who_is_not_one_of_its_users(
    monkeypatch: pytest.MonkeyPatch, tmp_path: object, log: CapturedLog
) -> None:
    # Step 6a with the real check, through the endpoint. A pod with credentials is not served
    # before phase 4; composed here, it shows the wiring.
    settings = made_up_settings(
        monkeypatch,
        **STAGING,
        VY_DECLINE_FILE=str(tmp_path),
        VY_PROFILE="investigator",
        VY_AGENT_ALLOWED_USERS=SOMEONE_ELSE,
    )
    async with running_pod(settings, sign_in=NoSignIn()) as pod:
        assert await pod.send(group_message("echo hello")) == 202
        assert pod.app.counts.value("dropped", reason="not_a_user", type="message") == 1
        assert len(pod.app.local) == 0
    (line,) = log.events("not_a_user")
    assert line["requester"] == PERSON
    assert log.events("request") == []
    assert ANALYST not in log.text
    assert SOMEONE_ELSE not in log.text


# --- what is refused until it is built


def test_the_local_mode_can_be_served(monkeypatch: pytest.MonkeyPatch) -> None:
    assert not_built_yet(made_up_settings(monkeypatch)) is None


def test_a_bot_with_credentials_is_not_served_before_its_guards_exist(
    monkeypatch: pytest.MonkeyPatch, tmp_path: object
) -> None:
    refused = not_built_yet(made_up_settings(monkeypatch, **STAGING, VY_DECLINE_FILE=str(tmp_path)))
    assert refused is not None
    setting, reason = refused
    assert setting == "VY_CLIENT_ID"
    assert "phase 4" in reason
    assert BOT["VY_CLIENT_SECRET"] not in reason


def test_socket_mode_and_the_decline_switch_are_not_built_yet(
    monkeypatch: pytest.MonkeyPatch, tmp_path: object
) -> None:
    socket_mode = made_up_settings(
        monkeypatch,
        **STAGING,
        VY_DELIVERY="socket",
        VY_DECLINE_FILE=str(tmp_path),
        VY_STOP_GRACE_SECONDS="65",
    )
    refused = not_built_yet(socket_mode)
    assert refused is not None
    assert refused[0] == "VY_DELIVERY"
    with_a_switch = made_up_settings(monkeypatch, VY_DECLINE_FILE=str(tmp_path))
    refused = not_built_yet(with_a_switch)
    assert refused is not None
    assert refused[0] == "VY_DECLINE_FILE"


async def test_serve_itself_refuses_what_is_not_built(
    monkeypatch: pytest.MonkeyPatch, tmp_path: object, log: CapturedLog
) -> None:
    # The entry point refuses first, with a line for a person. This is the same refusal for any
    # other caller: no path serves a bot with credentials before its guards exist.
    settings = made_up_settings(monkeypatch, **STAGING, VY_DECLINE_FILE=str(tmp_path))
    with pytest.raises(NotBuiltYetError) as caught:
        await serve(settings, stop=asyncio.Event())
    assert caught.value.setting == "VY_CLIENT_ID"
    assert log.lines == []


def test_the_local_mode_is_refused_in_a_cluster(monkeypatch: pytest.MonkeyPatch) -> None:
    # Principle I, FR-018: the local mode is for a developer's machine.
    settings = made_up_settings(monkeypatch)
    assert refused_here(settings) is None
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.0.0.1")
    refused = refused_here(settings)
    assert refused is not None
    setting, reason = refused
    assert setting == "VY_CLIENT_ID"
    assert "in a cluster" in reason
    assert "FR-018" in reason


def test_a_bot_with_credentials_is_not_refused_for_being_in_a_cluster(
    monkeypatch: pytest.MonkeyPatch, tmp_path: object
) -> None:
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.0.0.1")
    settings = made_up_settings(monkeypatch, **STAGING, VY_DECLINE_FILE=str(tmp_path))
    assert refused_here(settings) is None


async def test_serve_itself_refuses_the_local_mode_in_a_cluster(
    monkeypatch: pytest.MonkeyPatch, log: CapturedLog
) -> None:
    # As for what is not built: the refusal does not rest on the entry point alone.
    settings = made_up_settings(monkeypatch)
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.0.0.1")
    with pytest.raises(RefusedHereError) as caught:
        await serve(settings, stop=asyncio.Event())
    assert caught.value.setting == "VY_CLIENT_ID"
    assert log.lines == []


# --- starting and stopping (T121)


async def test_a_start_and_a_stop_each_say_so_and_the_last_counts_are_written(
    monkeypatch: pytest.MonkeyPatch, log: CapturedLog
) -> None:
    async with running_pod(made_up_settings(monkeypatch)) as pod:
        assert pod.app.role == "serving"
        assert await pod.send(group_message("lunch?", mention=False)) == 202
    assert [line["event"] for line in log.lines] == [
        "starting",
        "started",
        "arrived",
        "stopping",
        "counts",
        "stopped",
    ]
    (counts,) = log.events("counts")
    assert counts["counts"] == {
        "activities{admission=admitted,type=message}": 1,
        "dropped{reason=unaddressed,type=message}": 1,
    }
    # `stopped` says what the pod was when it was told to stop.
    assert log.events("stopped")[0]["role"] == "serving"


async def test_the_counts_are_written_at_their_interval(
    monkeypatch: pytest.MonkeyPatch, log: CapturedLog
) -> None:
    async with running_pod(made_up_settings(monkeypatch, VY_COUNTS_SECONDS="0.05")):
        await until(lambda: len(log.events("counts")) >= 2)
    assert len(log.events("counts")) >= 3  # and once more at the stop


async def test_the_sign_ins_renewal_runs_while_vy_does_and_ends_with_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: object
) -> None:
    sign_in = NoSignIn()
    settings = made_up_settings(monkeypatch, **STAGING, VY_DECLINE_FILE=str(tmp_path))
    async with running_pod(settings, sign_in=sign_in):
        await asyncio.sleep(0)
        assert sign_in.keeping_fresh
        assert not sign_in.stopped
    assert sign_in.stopped


async def test_in_the_local_mode_no_sign_in_exists_to_renew(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with running_pod(made_up_settings(monkeypatch)) as pod:
        assert pod.app.sign_in is None
        assert len(pod.app._background) == 1  # pyright: ignore[reportPrivateUsage]  # the counts' task alone


async def test_the_reply_clients_connector_is_closed_at_the_stop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with serve_replies() as service:
        async with running_pod(made_up_settings(monkeypatch), service) as pod:
            assert await pod.send(group_message("echo hello")) == 202
            connector = pod.app.clients._connector  # pyright: ignore[reportPrivateUsage]  # what the stop closes
            assert connector is not None
            assert not connector.closed
        assert connector.closed


async def test_a_request_still_in_flight_at_the_stop_is_logged_by_its_id(
    monkeypatch: pytest.MonkeyPatch, log: CapturedLog
) -> None:
    started = asyncio.Event()

    async def slow(request: Request, replier: Replier) -> None:
        started.set()
        await asyncio.sleep(30)

    # A grace period that leaves the stop a fifth of a second.
    settings = made_up_settings(monkeypatch, VY_STOP_GRACE_SECONDS="5.2")
    async with running_pod(settings) as pod:
        pod.app.registry.register("slow", slow)
        assert (await pod.post(group_message("slow"))).status_code == 202
        await started.wait()
    (line,) = log.events("unfinished")
    assert (line["activity"], line["level"]) == ("1798150291475", "warning")
    # What could not finish is ended with the pod, and nothing is left behind it.
    await asyncio.sleep(0)
    assert len(pod.app.inflight) == 0


async def test_a_request_in_flight_is_finished_before_the_stop_ends(
    monkeypatch: pytest.MonkeyPatch, log: CapturedLog
) -> None:
    started = asyncio.Event()

    async def brief(request: Request, replier: Replier) -> None:
        started.set()
        await asyncio.sleep(0.2)
        await replier.send("done")

    async with serve_replies() as service:
        async with running_pod(made_up_settings(monkeypatch), service) as pod:
            pod.app.registry.register("brief", brief)
            assert (await pod.post(group_message("brief"))).status_code == 202
            await started.wait()
        assert pod.replies == ["done"]
    assert log.events("unfinished") == []


# --- serving until told to stop


async def test_serve_runs_until_it_is_told_to_stop(
    monkeypatch: pytest.MonkeyPatch, log: CapturedLog
) -> None:
    stop = asyncio.Event()
    serving = asyncio.create_task(serve(made_up_settings(monkeypatch), stop=stop))
    await until(lambda: log.events("started"))
    assert not serving.done()
    stop.set()
    await serving
    assert [line["event"] for line in log.lines][-1] == "stopped"


@pytest.mark.skipif(os.name == "nt", reason="Windows sends no SIGTERM from inside the process")
async def test_serve_stops_on_sigterm(monkeypatch: pytest.MonkeyPatch, log: CapturedLog) -> None:
    serving = asyncio.create_task(serve(made_up_settings(monkeypatch)))
    await until(lambda: log.events("started"))
    os.kill(os.getpid(), signal.SIGTERM)
    async with asyncio.timeout(10):
        await serving
    assert log.events("stopped")[0]["role"] == "serving"
    asyncio.get_running_loop().remove_signal_handler(signal.SIGTERM)
    asyncio.get_running_loop().remove_signal_handler(signal.SIGINT)


async def test_an_address_that_is_taken_refuses_the_start_and_names_the_setting(
    monkeypatch: pytest.MonkeyPatch, log: CapturedLog
) -> None:
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        settings = made_up_settings(monkeypatch, VY_HTTP_PORT=str(taken.getsockname()[1]))
        with pytest.raises(CantListenError):
            await serve(settings, stop=asyncio.Event())
    (line,) = log.events("refused_to_start")
    assert (line["setting"], line["level"]) == ("VY_HTTP_PORT", "error")
    # It was still starting when it stopped, and says so (FR-025).
    assert log.events("stopped")[0]["role"] == "starting"


async def test_an_error_of_the_network_at_the_start_is_not_named_an_address(
    monkeypatch: pytest.MonkeyPatch, log: CapturedLog
) -> None:
    # OSError is a wide class: a connection that is reset is one. Only the address that can't
    # be bound is a refusal that names the port.
    async def fails(self: HttpDelivery, handling: Handling) -> None:
        raise ConnectionResetError("made-up")

    monkeypatch.setattr(HttpDelivery, "start", fails)
    with pytest.raises(ConnectionResetError):
        await serve(made_up_settings(monkeypatch), stop=asyncio.Event())
    assert log.events("refused_to_start") == []
    assert log.events("stopped")[0]["role"] == "starting"
