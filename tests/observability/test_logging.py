"""The log's field list, and the silencing of what libraries log (FR-028, R18)."""

import io
import json
import logging
import sys
import threading
import warnings
from typing import Any

import pytest

from tests.conftest import CapturedLog
from vy_agent.observability.logging import (
    FIELDS,
    Events,
    UnlistedFieldError,
    configure_logging,
    emit,
    install_exception_hooks,
    where_raised,
)
from vy_agent.settings import log_name

MARKER = "marker-5c1e"


def test_a_line_is_json_with_when_level_event_and_pod_first(log: CapturedLog) -> None:
    emit("request", activity="1798150291475", outcome="handled", ack_ms=3)
    (line,) = log.lines
    assert list(line)[:4] == ["at", "level", "event", "pod"]
    assert line["event"] == "request"
    assert line["level"] == "info"
    assert line["pod"] == "test-pod"
    assert str(line["at"]).endswith("Z")
    assert (line["activity"], line["outcome"], line["ack_ms"]) == ("1798150291475", "handled", 3)


def test_every_line_written_once_the_settings_are_read_carries_its_profile() -> None:
    stream = io.StringIO()
    configure_logging(pod="pod-1", profile="investigator", stream=stream, strict=True)
    emit("starting", role="starting")
    emit("counts", counts={"duplicates": 1})
    logging.getLogger("some_library").error("refused input: %s", MARKER)
    lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert [line["event"] for line in lines] == ["starting", "counts", "library_error"]
    assert all(line["profile"] == "investigator" for line in lines)
    assert list(lines[0])[:5] == ["at", "level", "event", "pod", "profile"]


def test_a_line_written_before_the_settings_are_read_carries_the_pod_alone(
    log: CapturedLog,
) -> None:
    # The log is set up before the settings are read, with no profile yet (FR-074).
    emit("refused_to_start", level="error", setting="VY_PROFILE")
    assert "profile" not in log.lines[0]
    assert log.lines[0]["pod"] == "test-pod"


def test_a_profile_vy_does_not_have_is_not_written() -> None:
    stream = io.StringIO()
    configure_logging(pod="pod-1", profile="a third agent", stream=stream)
    emit("starting")
    line = json.loads(stream.getvalue())
    assert "profile" not in line
    assert line["withheld"] == ["profile"]


@pytest.mark.usefixtures("hooks")
def test_a_plain_threads_line_carries_the_profile_too() -> None:
    stream = io.StringIO()
    configure_logging(pod="pod-1", profile="assistant", stream=stream, strict=True)

    def fail() -> None:
        raise KeyError(MARKER)

    thread = threading.Thread(target=fail)
    thread.start()
    thread.join()
    line = json.loads(stream.getvalue())
    assert (line["event"], line["profile"], line["pod"]) == ("unhandled", "assistant", "pod-1")


@pytest.mark.parametrize(
    "name", ["VY_CASE_MCP_URL", "vy_case_token_url", "VY_CASE_" + "X" * 70, "vy_case_mcp.port"]
)
def test_the_name_the_settings_give_the_log_has_the_logs_own_form(
    log: CapturedLog, name: str
) -> None:
    # The form of a setting's name is written in two modules. This holds them together.
    emit("refused_to_start", level="error", setting=log_name(name))
    assert str(log.lines[0]["setting"]).startswith("VY_CASE_")
    assert "withheld" not in log.lines[0]


def test_a_field_that_is_none_is_left_out(log: CapturedLog) -> None:
    emit("socket_lost", region="emea", code=None)
    assert "code" not in log.lines[0]


@pytest.mark.parametrize("field", ["text", "name", "email", "token", "message", "body"])
def test_a_field_outside_the_list_fails_a_test(field: str) -> None:
    assert field not in FIELDS
    fields: dict[str, Any] = {field: MARKER}
    with pytest.raises(UnlistedFieldError):
        emit("request", **fields)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("host", "Evil Host/with path"),
        ("host", "a" * 254),
        ("error", "ValueError: " + MARKER),
        ("cause", "Closed By " + MARKER),
        ("where", MARKER),
        ("logger", "some logger " + MARKER),
        ("activity", {"nested": MARKER}),
        ("fields", [MARKER, 3]),
        ("fields", ["two words"]),
        ("counts", {"requests": MARKER}),
        ("counts", {"two words": 1}),
        # A listed field handed the wrong variable: what a person typed.
        ("command", "please summarise " + MARKER),
        ("command", "Summarise"),
        ("conversation", "the chat about " + MARKER),
        ("requester", "A Person"),
        ("outcome", "handled, mostly"),
        ("state", "On"),
        ("type", "message " + MARKER),
        ("setting", "the secret is " + MARKER),
        ("setting", "CLIENT_SECRET"),
        ("activity", "x" * 257),
        ("ack_ms", "3"),
        ("ack_ms", True),
        ("forced", "yes"),
        ("pod", "a pod " + MARKER),
    ],
)
def test_a_value_of_the_wrong_form_fails_a_test(field: str, value: object) -> None:
    fields: dict[str, Any] = {field: value}
    with pytest.raises(UnlistedFieldError):
        emit("request", **fields)


def test_every_field_on_the_list_has_a_form() -> None:
    # No field takes any text at all: a sentence fits none of them.
    # (`at`, `level` and `event` are the log's own to fill in.)
    sentence = "what a person typed"
    for field in FIELDS - {"at", "level", "event"}:
        fields: dict[str, Any] = {field: sentence}
        with pytest.raises(UnlistedFieldError):
            emit("request", **fields)
    with pytest.raises(UnlistedFieldError):
        emit(sentence)


def test_at_run_time_an_unlisted_field_is_dropped_and_the_line_is_kept() -> None:
    stream = io.StringIO()
    configure_logging(pod="pod-1", stream=stream)
    emit("request", activity="1", text=MARKER, host="Not A Host " + MARKER, error="ValueError")
    line = json.loads(stream.getvalue())
    assert line["activity"] == "1"
    assert line["error"] == "ValueError"
    assert "text" not in line
    assert "host" not in line
    assert MARKER not in stream.getvalue()


def test_a_line_names_the_fields_it_lost() -> None:
    stream = io.StringIO()
    configure_logging(pod="pod-1", stream=stream)
    fields: dict[str, Any] = {
        "conversation": "a chat " + MARKER,
        "command": "two words",
        "text": MARKER,
        "not a name " + MARKER: 1,
    }
    emit("request", activity="1", **fields)
    line = json.loads(stream.getvalue())
    assert line["withheld"] == ["command", "conversation", "other", "text"]
    assert line["activity"] == "1"
    assert MARKER not in stream.getvalue()


def test_a_line_that_lost_nothing_says_nothing_of_it(log: CapturedLog) -> None:
    emit("request", activity="1")
    assert "withheld" not in log.lines[0]


def test_the_ids_teams_gives_fit_their_fields(log: CapturedLog) -> None:
    emit(
        "request",
        conversation="19:0123456789abcdef0123456789abcdef@thread.tacv2;messageid=1798150291475",
        requester="29:1abcDEF-user_id-with:colon",
        activity="1798150291475",
        type="conversationUpdate",
        command="echo",
        outcome="handled",
    )
    assert "withheld" not in log.lines[0]
    assert len(log.lines[0]) == 10


def test_the_level_decides_what_is_written() -> None:
    stream = io.StringIO()
    configure_logging(level="warning", stream=stream)
    emit("request")
    emit("store", level="warning", state="unavailable")
    assert [json.loads(line)["event"] for line in stream.getvalue().splitlines()] == ["store"]


def test_the_core_port_writes_the_same_line(log: CapturedLog) -> None:
    Events().emit("switch", state="on")
    assert log.events("switch")[0]["state"] == "on"


# --- what libraries log


def test_a_librarys_error_keeps_its_loggers_name_and_the_exceptions_type(log: CapturedLog) -> None:
    library = logging.getLogger("some_library.client")
    try:
        raise ValueError(f"refused input: {MARKER}")
    except ValueError:
        library.exception("request failed for %s", MARKER)
    (line,) = log.events("library_error")
    assert line["logger"] == "some_library.client"
    assert line["error"] == "ValueError"
    assert line["level"] == "error"
    assert str(line["where"]).startswith("tests.observability.test_logging:")
    assert MARKER not in log.text


@pytest.mark.parametrize("level", [logging.DEBUG, logging.INFO, logging.WARNING])
def test_a_library_below_an_error_is_silent(log: CapturedLog, level: int) -> None:
    logging.getLogger("some_library").log(level, "token=%s", MARKER)
    assert log.text == ""


def test_the_copied_transports_loggers_are_libraries_too(log: CapturedLog) -> None:
    transport = logging.getLogger("vy_agent.delivery.socket.transport.connection")
    transport.warning("Socket Mode activity handler raised %s", MARKER)
    assert log.text == ""
    transport.error("negotiate failed for wss://host.example.test/?access_token=%s", MARKER)
    (line,) = log.events("library_error")
    assert line["logger"] == "vy_agent.delivery.socket.transport.connection"
    assert MARKER not in log.text


def test_a_library_that_set_itself_up_first_is_taken_over() -> None:
    noisy = logging.getLogger("noisy_library")
    own = io.StringIO()
    noisy.addHandler(logging.StreamHandler(own))
    noisy.setLevel(logging.DEBUG)
    noisy.propagate = False
    stream = io.StringIO()
    configure_logging(stream=stream, strict=True)
    noisy.debug("body: %s", MARKER)
    noisy.error("body: %s", MARKER)
    assert own.getvalue() == ""
    assert [json.loads(line)["event"] for line in stream.getvalue().splitlines()] == [
        "library_error"
    ]
    assert MARKER not in stream.getvalue()


def test_a_warning_is_not_written(log: CapturedLog, capsys: pytest.CaptureFixture[str]) -> None:
    warnings.simplefilter("always")
    warnings.warn(f"value {MARKER} is deprecated", DeprecationWarning, stacklevel=1)
    assert log.text == ""
    assert MARKER not in capsys.readouterr().err


# --- an exception nothing handled


@pytest.fixture
def hooks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Vy's exception hooks for one test, with Python's own put back after it."""
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    monkeypatch.setattr(sys, "unraisablehook", sys.unraisablehook)
    install_exception_hooks()


@pytest.mark.usefixtures("hooks")
def test_an_unhandled_exception_is_its_type_and_place(log: CapturedLog) -> None:
    try:
        raise RuntimeError(f"could not parse {MARKER}")
    except RuntimeError as error:
        sys.excepthook(type(error), error, error.__traceback__)
    (line,) = log.events("unhandled")
    assert line["error"] == "RuntimeError"
    assert str(line["where"]).startswith("tests.observability.test_logging:")
    assert MARKER not in log.text


@pytest.mark.usefixtures("hooks")
def test_an_unhandled_exception_in_a_thread_is_written_the_same_way(log: CapturedLog) -> None:

    def fail() -> None:
        raise KeyError(MARKER)

    thread = threading.Thread(target=fail)
    thread.start()
    thread.join()
    (line,) = log.events("unhandled")
    assert line["error"] == "KeyError"
    # A plain thread starts with an empty context, and the line still says which pod.
    assert line["pod"] == "test-pod"
    assert MARKER not in log.text


@pytest.mark.usefixtures("hooks")
def test_a_hook_that_can_not_write_prints_nothing_of_what_it_was_hiding(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # When a hook raises, Python prints the exception the hook was given, message and all.
    closed = io.StringIO()
    configure_logging(stream=closed, strict=True)
    closed.close()
    try:
        raise RuntimeError(f"could not parse {MARKER}")
    except RuntimeError as error:
        sys.excepthook(type(error), error, error.__traceback__)

    def fail() -> None:
        raise KeyError(MARKER)

    thread = threading.Thread(target=fail)
    thread.start()
    thread.join()

    class Finalized:
        def __del__(self) -> None:
            raise ValueError(f"could not release {MARKER}")

    Finalized()
    captured = capsys.readouterr()
    assert MARKER not in captured.err + captured.out


@pytest.mark.usefixtures("hooks")
def test_a_keyboard_interrupt_is_not_an_error(log: CapturedLog) -> None:
    sys.excepthook(KeyboardInterrupt, KeyboardInterrupt(), None)
    assert log.text == ""


def test_no_place_without_a_traceback() -> None:
    assert where_raised(None) is None


@pytest.mark.usefixtures("hooks")
def test_an_exception_python_could_not_raise_is_its_type_and_place(
    log: CapturedLog, capsys: pytest.CaptureFixture[str]
) -> None:
    class Finalized:
        def __del__(self) -> None:
            raise ValueError(f"could not release {MARKER}")

    Finalized()
    (line,) = log.events("unhandled")
    assert line["error"] == "ValueError"
    assert str(line["where"]).startswith("tests.observability.test_logging:")
    assert MARKER not in log.text
    assert MARKER not in capsys.readouterr().err


def test_a_line_that_can_not_be_written_does_not_fail_the_library_or_print_its_message(
    capsys: pytest.CaptureFixture[str],
) -> None:
    closed = io.StringIO()
    configure_logging(stream=closed, strict=True)
    closed.close()
    logging.getLogger("some_library").error("refused input: %s", MARKER)
    captured = capsys.readouterr()
    assert MARKER not in captured.err + captured.out
    assert logging.raiseExceptions is False


def test_another_handler_that_fails_prints_no_record(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(stream=io.StringIO(), strict=True)

    class Failing(logging.StreamHandler):  # pyright: ignore[reportMissingTypeArgument]  # the handler's stream type is not the point
        def emit(self, record: logging.LogRecord) -> None:
            try:
                raise OSError("disk full")
            except OSError:
                self.handleError(record)

    library = logging.getLogger("library_with_its_own_handler")
    library.addHandler(Failing())
    library.error("body: %s", MARKER)
    library.removeHandler(library.handlers[0])
    assert MARKER not in capsys.readouterr().err
