"""The entry point: `vy-agent` and its subcommands."""

import asyncio
import json
import os
import socket
import sys
import threading

import pytest

from tests.standins.pod import free_port
from vy_agent import __main__ as entry
from vy_agent.__main__ import main
from vy_agent.app import serve
from vy_agent.pod import new_pod_id
from vy_agent.settings import Settings


async def _serve_and_stop_at_once(settings: Settings) -> None:
    """Vy as `main` runs it, told to stop as soon as it has started."""
    stop = asyncio.Event()
    stop.set()
    await serve(settings, stop=stop)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.startswith("VY_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("VY_HTTP_PORT", str(free_port()))
    # `main` serves until a signal comes. Here it is told to stop at once.
    monkeypatch.setattr(entry, "serve", _serve_and_stop_at_once)
    # Vy installs its exception hooks when it starts; Python's own go back after each test.
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    monkeypatch.setattr(sys, "unraisablehook", sys.unraisablehook)


def _events(text: str) -> list[dict[str, object]]:
    return [json.loads(line) for line in text.splitlines() if line.startswith("{")]


def test_with_no_settings_vy_starts_in_the_local_mode(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([], env_file=None) == 0
    events = _events(capsys.readouterr().out)
    assert [event["event"] for event in events] == [
        "starting",
        "started",
        "stopping",
        "counts",
        "stopped",
    ]
    assert len({event["pod"] for event in events}) == 1
    assert (events[0]["role"], events[1]["role"], events[-1]["role"]) == (
        "starting",
        "serving",
        "serving",
    )


def test_a_bot_with_credentials_is_refused_until_its_guards_are_built(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Nothing of Vy may face Teams before the token and tenant checks exist (spec 002, phase 4).
    monkeypatch.setenv("VY_CLIENT_ID", "11111111-1111-4111-8111-111111111111")
    monkeypatch.setenv("VY_TENANT_ID", "22222222-2222-4222-8222-222222222222")
    monkeypatch.setenv("VY_CLIENT_SECRET", "made-up-secret-5a9f")
    monkeypatch.setenv("VY_ALLOWED_CONVERSATIONS", "19:0123456789abcdef@thread.v2")
    assert main([], env_file=None) == 3
    captured = capsys.readouterr()
    (line,) = _events(captured.out)
    assert (line["event"], line["setting"], line["level"]) == (
        "refused_to_start",
        "VY_CLIENT_ID",
        "error",
    )
    # The settings were read, so the line says which agent wrote it (FR-074).
    assert line["profile"] == "assistant"
    assert "VY_CLIENT_ID: Vy does not run with a bot's credentials yet" in captured.err
    assert "made-up-secret-5a9f" not in captured.out + captured.err


def test_a_decline_file_is_refused_until_the_switch_is_built(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # A switch that is set and not read would be believed to work.
    monkeypatch.setenv("VY_DECLINE_FILE", "/nonexistent/decline")
    assert main([], env_file=None) == 3
    captured = capsys.readouterr()
    assert [event["setting"] for event in _events(captured.out)] == ["VY_DECLINE_FILE"]
    assert "VY_DECLINE_FILE: the decline switch is not built yet" in captured.err


def test_a_port_that_is_taken_stops_vy_and_names_the_settings(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        monkeypatch.setenv("VY_HTTP_PORT", str(taken.getsockname()[1]))
        assert main([], env_file=None) == 2
    captured = capsys.readouterr()
    events = _events(captured.out)
    assert [event["setting"] for event in events if event["event"] == "refused_to_start"] == [
        "VY_HTTP_PORT"
    ]
    assert events[-1]["event"] == "stopped"
    assert events[-1]["role"] == "starting"
    assert "VY_HTTP_HOST, VY_HTTP_PORT: the messaging endpoint can't listen" in captured.err


def test_an_error_that_is_not_the_address_is_not_reported_as_a_port_that_is_taken(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # `serve` is the start, the hours of serving and the stop. An error of the network that
    # leaves it, as one may when a connection is closed at the stop, is not a refusal to start.
    async def fails(settings: Settings) -> None:
        raise ConnectionResetError("made-up")

    monkeypatch.setattr(entry, "serve", fails)
    with pytest.raises(ConnectionResetError):
        main([], env_file=None)
    assert "can't listen" not in capsys.readouterr().err


def test_with_no_credentials_vy_refuses_to_start_in_a_cluster(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Principle I, FR-018: the local mode takes activities from anyone who reaches it.
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.0.0.1")
    assert main([], env_file=None) == 2
    captured = capsys.readouterr()
    (line,) = _events(captured.out)
    assert (line["event"], line["setting"], line["level"]) == (
        "refused_to_start",
        "VY_CLIENT_ID",
        "error",
    )
    assert "VY_CLIENT_ID: Vy has no credentials and is in a cluster" in captured.err


def test_the_lines_of_a_start_say_which_agent_wrote_them(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([], env_file=None) == 0
    assert {event["profile"] for event in _events(capsys.readouterr().out)} == {"assistant"}
    monkeypatch.setenv("VY_PROFILE", "investigator")
    assert main([], env_file=None) == 0
    assert {event["profile"] for event in _events(capsys.readouterr().out)} == {"investigator"}


def test_a_refusal_over_a_setting_is_written_before_the_profile_is_known(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("VY_PROFILE", "a third agent")
    assert main([], env_file=None) == 2
    captured = capsys.readouterr()
    (line,) = _events(captured.out)
    assert (line["event"], line["setting"]) == ("refused_to_start", "VY_PROFILE")
    assert "profile" not in line
    assert "pod" in line
    assert "VY_PROFILE: must be assistant or investigator" in captured.err


def test_the_assistant_refuses_to_start_with_a_case_setting_and_says_where_it_can_come_from(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    marker = "made-up-secret-2b7d"
    monkeypatch.setenv("vy_case_client_secret", marker)
    monkeypatch.setenv("VY_CASE_MCP_SERVICE_HOST_" + "X" * 60, "10.0.0.7")
    monkeypatch.delenv("KUBERNETES_SERVICE_HOST", raising=False)
    assert main([], env_file=None) == 2
    captured = capsys.readouterr()
    # Standard error carries each name as it was found; the log has it in upper case, or the
    # start that was refused where the name has not a setting's form.
    assert "vy_case_client_secret: belongs to the investigator" in captured.err
    assert "a Service of the pod's namespace" in captured.err
    assert "enableServiceLinks" not in captured.err
    assert sorted(str(event["setting"]) for event in _events(captured.out)) == [
        "VY_CASE_",
        "VY_CASE_CLIENT_SECRET",
    ]
    assert marker not in captured.out + captured.err


def test_in_a_cluster_a_refusal_says_once_that_a_service_may_have_set_a_name(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # A Service named `vy-http` sets this in every pod started after it.
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.0.0.1")
    monkeypatch.setenv("VY_HTTP_PORT", "tcp://10.0.0.7:3978")
    monkeypatch.setenv("VY_HEALTH_PORT", "tcp://10.0.0.8:8080")
    assert main([], env_file=None) == 2
    captured = capsys.readouterr()
    assert "VY_HTTP_PORT: must be a port, 1 to 65535" in captured.err
    assert captured.err.count("enableServiceLinks: false") == 1
    assert "10.0.0.7" not in captured.out + captured.err


def test_run_is_the_default_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run"], env_file=None) == 0
    assert "starting" in capsys.readouterr().out


def test_a_broken_setting_stops_vy_and_names_itself(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("VY_CLIENT_SECRET", "made-up-secret-4e1b")
    assert main([], env_file=None) == 2
    captured = capsys.readouterr()
    assert "VY_CLIENT_ID: required" in captured.err
    assert "VY_TENANT_ID: required" in captured.err
    assert "made-up-secret-4e1b" not in captured.err + captured.out
    refused = [event for event in _events(captured.out) if event["event"] == "refused_to_start"]
    assert {event["setting"] for event in refused} == {
        "VY_CLIENT_ID",
        "VY_TENANT_ID",
        "VY_ALLOWED_CONVERSATIONS",
    }
    assert all(event["level"] == "error" for event in refused)


def test_an_environment_vy_does_not_know_stops_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("VY_ENVIRONMENT", "prod")
    assert main([], env_file=None) == 2
    assert "VY_ENVIRONMENT: must be development, staging or production" in capsys.readouterr().err


def test_the_log_and_the_hooks_are_ready_before_the_settings_are_read(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # The lines that read the settings hold every secret. An exception there that nothing
    # handled must find Vy's hook and not Python's, which prints the message.
    marker = "made-up-secret-9d2c"
    pythons_own = sys.excepthook

    def fail(env_file: str | None) -> Settings:
        del env_file
        assert sys.excepthook is not pythons_own
        raise RuntimeError(f"could not read {marker}")

    monkeypatch.setattr(entry, "load_settings", fail)
    with pytest.raises(RuntimeError) as caught:
        main([], env_file=None)
    sys.excepthook(RuntimeError, caught.value, caught.value.__traceback__)
    captured = capsys.readouterr()
    (line,) = _events(captured.out)
    assert (line["event"], line["error"]) == ("unhandled", "RuntimeError")
    assert "pod" in line
    assert marker not in captured.out + captured.err


def test_vy_starts_with_no_key_log_in_its_environment(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("SSLKEYLOGFILE", "/nonexistent/keys.log")
    assert main([], env_file=None) == 0
    assert "SSLKEYLOGFILE" not in os.environ
    assert "starting" in capsys.readouterr().out


@pytest.mark.parametrize("command", [["probe", "ready"], ["manifest"]])
def test_the_later_subcommands_say_they_are_not_built(
    command: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(command, env_file=None) == 3
    assert "not built yet" in capsys.readouterr().err


def test_a_pod_id_is_the_host_and_a_suffix_made_at_start() -> None:
    first, second = new_pod_id(), new_pod_id()
    assert first != second
    assert first.rsplit("-", 1)[0] == second.rsplit("-", 1)[0]
    assert len(first.rsplit("-", 1)[1]) == 6
