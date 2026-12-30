"""The entry point: `vy-agent` and its subcommands."""

import json

import pytest

from vy_agent.__main__ import main
from vy_agent.pod import new_pod_id


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    import os

    for name in list(os.environ):
        if name.startswith("VY_"):
            monkeypatch.delenv(name)


def _events(text: str) -> list[dict[str, object]]:
    return [json.loads(line) for line in text.splitlines() if line.startswith("{")]


def test_with_no_settings_vy_starts_in_the_local_mode(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([], env_file=None) == 0
    events = _events(capsys.readouterr().out)
    assert [event["event"] for event in events] == ["starting", "stopped"]
    assert events[0]["pod"] == events[1]["pod"]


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
