"""Vy's log: one JSON line for each event, with listed fields only.

Nothing Vy logs may hold a message's text, a name, an email address, a token or a secret
(spec 002, FR-028; constitution principle VI). So a line may carry only the fields listed in
`specs/002-bot-foundation/contracts/logs-and-counts.md`, none of which is text a person wrote. A
field outside the list is dropped when Vy runs and fails the tests, so that a new field is a
reviewed change to the list.

A name on the list is not enough: a listed field could still be handed the wrong variable. So
every field has a form as well, an ID's, a word's, a number's, and no form has room for white
space. A value that does not fit is dropped like a field outside the list, and the line says
which fields it lost, in `withheld`, so that a line with no conversation on it is not a puzzle.

Vy writes its own lines through `emit`. Everything that reaches Python's own `logging` is a
library's, the copied socket-mode transport included, whose loggers carry Vy's package name
because its files sit in Vy's package. A library's message can quote the input it refused, so only
errors are kept, and of each only the logger's name and the exception's type. The same holds for
an exception nothing handled: its type and the place it was raised, never its message.
"""

import contextlib
import logging
import re
import sys
import threading
import traceback
import types
from collections.abc import Mapping
from typing import Any, TextIO

import structlog
from structlog.typing import EventDict, WrappedLogger

from vy_agent.core.inbound import Inbound
from vy_agent.core.once import OncePer

# The fields a line may carry (contracts/logs-and-counts.md, "Fields").
FIELDS = frozenset(
    {
        *("at", "level", "event", "pod", "profile"),
        *("activity", "conversation", "requester", "type", "outcome", "command"),
        *("ack_ms", "reply_ms", "delay_ms"),
        *("envelope", "connection", "region"),
        *("cause", "error", "code", "silent_s"),
        *("role", "stop", "waited_s", "forced", "taker"),
        *("setting", "host", "state"),
        *("count", "frames", "longest_s", "seconds"),
        *("fields", "has_mentions"),
        *("logger", "where", "counts"),
        "withheld",
    }
)

_HOST = re.compile(r"[a-z0-9.-]{1,253}")
_TYPE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.]{0,119}")
_WORD = re.compile(r"[a-z][a-z0-9_]{0,39}")
_LOGGER = re.compile(r"[A-Za-z0-9_.]{1,120}")
_WHERE = re.compile(r"[A-Za-z0-9_.]{1,120}:\d{1,7}")
# An opaque ID: printable characters and no white space, so not a sentence.
_ID = re.compile(r"[\x21-\x7e]{1,256}")
_AT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,9})?Z")
_POD = re.compile(r"[A-Za-z0-9._-]{1,120}")
_SETTING = re.compile(r"VY_[A-Z0-9_]{1,60}")
_ACTIVITY_TYPE = re.compile(r"[A-Za-z][A-Za-z0-9_/.-]{0,59}")
_FIELD_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.]{0,59}")
_COUNT = re.compile(r"[a-z][a-z_]{0,59}(\{[A-Za-z0-9_.,=-]{1,240}\})?")

# The form of each field that is text. None has room for white space.
_FORMS: Mapping[str, re.Pattern[str]] = {
    "at": _AT,
    "pod": _POD,
    "profile": re.compile(r"assistant|investigator"),
    **dict.fromkeys(("level", "event"), _WORD),
    **dict.fromkeys(
        ("activity", "conversation", "requester", "envelope", "connection", "taker"), _ID
    ),
    "type": _ACTIVITY_TYPE,
    **dict.fromkeys(("outcome", "command", "role", "stop", "state", "region", "cause"), _WORD),
    "error": _TYPE_NAME,
    "setting": _SETTING,
    "host": _HOST,
    "logger": _LOGGER,
    "where": _WHERE,
}
_NUMBERS = frozenset(
    {
        *("ack_ms", "reply_ms", "delay_ms", "silent_s", "waited_s"),
        *("code", "count", "frames", "longest_s", "seconds"),
    }
)
_FLAGS = frozenset({"forced", "has_mentions"})
# Fields that are a list of names: the fields an update carried, and the fields a line lost.
_NAMES = frozenset({"fields", "withheld"})
_MOST_NAMES = 50


class UnlistedFieldError(Exception):
    """A log line was given a field, or a value, that the contract does not list."""


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _allowed(name: str, value: object) -> bool:
    """Whether a field is on the list and its value has the field's form."""
    if name in _FORMS:
        return isinstance(value, str) and _FORMS[name].fullmatch(value) is not None
    if name in _NUMBERS:
        return _is_number(value)
    if name in _FLAGS:
        return isinstance(value, bool)
    if name in _NAMES:
        return (
            isinstance(value, (list, tuple))
            and len(value) <= _MOST_NAMES
            and all(isinstance(item, str) and _FIELD_NAME.fullmatch(item) for item in value)
        )
    if name == "counts":
        return isinstance(value, Mapping) and all(
            isinstance(key, str) and _COUNT.fullmatch(key) and _is_number(number)
            for key, number in value.items()
        )
    return False


class _OnlyListedFields:
    """Keeps a line's listed fields whose values have their form, and names the rest in
    `withheld`. In strict mode, as the tests run it, any other field or value raises."""

    def __init__(self, *, strict: bool) -> None:
        self.strict = strict

    def __call__(self, logger: WrappedLogger, method: str, event: EventDict) -> EventDict:
        del logger, method
        kept: EventDict = {}
        withheld: set[str] = set()
        for name, value in event.items():
            if _allowed(name, value):
                kept[name] = value
            elif self.strict:
                raise UnlistedFieldError(name)
            else:
                # A field's name comes from Vy's code. One that is not a plain word is not shown.
                withheld.add(name if _WORD.fullmatch(name) else "other")
        if withheld:
            kept["withheld"] = sorted(withheld)[:_MOST_NAMES]
        return kept


class _WithPod:
    """Puts the pod's ID on every line and, once the settings are read, which agent the pod runs
    as (FR-074). Each is one value for the whole process, so neither is kept in a context
    variable: a thread that was not started from the event loop begins with an empty context,
    and its lines would have no pod."""

    def __init__(self, pod: str | None, profile: str | None = None) -> None:
        self._pod = pod
        self._profile = profile

    def __call__(self, logger: WrappedLogger, method: str, event: EventDict) -> EventDict:
        del logger, method
        if self._pod is not None:
            event.setdefault("pod", self._pod)
        if self._profile is not None:
            event.setdefault("profile", self._profile)
        return event


def _ordered(logger: WrappedLogger, method: str, event: EventDict) -> EventDict:
    """When, how serious and what first, then the rest by name: a line reads the same every time."""
    del logger, method
    names = ("at", "level", "event", "pod", "profile")
    first = {name: event[name] for name in names if name in event}
    return {**first, **{name: event[name] for name in sorted(event) if name not in first}}


def where_raised(trace: types.TracebackType | None) -> str | None:
    """The module and line an exception was raised at: a place in code, never its message."""
    frames = traceback.extract_tb(trace)
    if not frames or trace is None:
        return None
    last = trace
    while last.tb_next is not None:
        last = last.tb_next
    module = last.tb_frame.f_globals.get("__name__", "")
    place = f"{module}:{frames[-1].lineno}"
    return place if _WHERE.fullmatch(place) else None


class _LibraryErrors(logging.Handler):
    """A library's error as one line: its logger's name, the exception's type and the place it
    was raised, no message."""

    def emit(self, record: logging.LogRecord) -> None:
        error = record.exc_info[1] if record.exc_info else None
        trace = record.exc_info[2] if record.exc_info else None
        # A line that can't be written must not reach the library that logged: it would fail
        # the library's own work, and `logging` would print the record, message and all.
        with contextlib.suppress(Exception):
            emit(
                "library_error",
                level="error",
                logger=record.name if _LOGGER.fullmatch(record.name) else None,
                error=type(error).__name__ if error is not None else None,
                where=where_raised(trace),
            )


def configure_logging(
    *,
    level: str = "info",
    pod: str | None = None,
    profile: str | None = None,
    stream: TextIO | None = None,
    strict: bool = False,
) -> None:
    """Sets up Vy's log, and takes over Python's `logging` and warnings for the libraries.

    `strict` makes a field outside the list raise; the tests run that way. `profile` is given
    once the settings are read; a line written before that carries the pod's ID alone (FR-074).
    """
    structlog.reset_defaults()
    structlog.contextvars.clear_contextvars()
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            _WithPod(pod, profile),
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True, key="at"),
            _OnlyListedFields(strict=strict),
            _ordered,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            logging.getLevelNamesMapping()[level.upper()]
        ),
        logger_factory=structlog.WriteLoggerFactory(file=stream or sys.stdout),
        cache_logger_on_first_use=False,
    )

    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
    root.addHandler(_LibraryErrors())
    root.setLevel(logging.ERROR)
    # A library that set its own level, or its own handler, still ends at the root's.
    for name in list(logging.root.manager.loggerDict):
        library = logging.getLogger(name)
        library.setLevel(logging.NOTSET)
        library.propagate = True
        for handler in list(library.handlers):
            library.removeHandler(handler)
    # A warning's text can quote a value, so warnings go the libraries' way and are not errors.
    logging.captureWarnings(True)
    # When a handler fails, `logging` prints the record it was handling, message and all.
    logging.raiseExceptions = False


def emit(event: str, *, level: str = "info", **fields: object) -> None:
    """Writes one line. A field that is None is left out."""
    present = {name: value for name, value in fields.items() if value is not None}
    getattr(structlog.get_logger(), level)(event, **present)


def install_exception_hooks() -> None:
    """Writes an exception nothing handled as its type and place: in the main thread, in any
    other, and where Python could not raise it at all.

    A hook must not fail. When one does, Python prints the exception the hook was given, with
    its message, which is what the hook is there to keep out. So a line that can't be written,
    as when the log's pipe has closed, is given up.
    """

    def write(kind: type[BaseException] | None, trace: types.TracebackType | None) -> None:
        with contextlib.suppress(Exception):
            emit(
                "unhandled",
                level="error",
                error=kind.__name__ if kind is not None else None,
                where=where_raised(trace),
            )

    def unhandled(
        kind: type[BaseException], error: BaseException, trace: types.TracebackType | None
    ) -> None:
        del error
        if not issubclass(kind, KeyboardInterrupt):
            write(kind, trace)

    def unhandled_in_thread(args: threading.ExceptHookArgs) -> None:
        write(args.exc_type, args.exc_traceback)

    def unraisable(args: Any) -> None:
        # An exception Python could not raise, as in a finalizer: by default its message is printed.
        write(args.exc_type, args.exc_traceback)

    sys.excepthook = unhandled
    threading.excepthook = unhandled_in_thread
    sys.unraisablehook = unraisable


class Events:
    """Vy's log as the core sees it: an event's name and its listed fields."""

    def emit(self, event: str, **fields: object) -> None:
        level = fields.pop("level", "info")
        emit(event, level=str(level), **fields)


class Arrivals:
    """The arrival log (FR-065): one line for each activity from a listed conversation, as it
    arrives. It holds IDs and the type, and nothing of the text or the sender.

    It exists outside production only: as production the composition root builds none, and no
    setting makes it build one.
    """

    def __init__(self, *, unlisted_lines: OncePer | None = None) -> None:
        # The conversations that have had their `unlisted` line this hour: a table of a fixed
        # size, so that repeating a mention can't fill the log (research.md, R18).
        self._unlisted = OncePer() if unlisted_lines is None else unlisted_lines

    def arrived(self, inbound: Inbound) -> None:
        arrival = inbound.arrival
        emit(
            "arrived",
            activity=inbound.id,
            type=inbound.type,
            conversation=inbound.conversation_id,
            envelope=arrival.envelope_id if arrival else None,
            connection=arrival.connection if arrival else None,
            region=arrival.region if arrival else None,
        )

    def unlisted(self, conversation_id: str) -> None:
        """The one line FR-016 allows for an addressed message from a conversation that is not
        listed: its ID and nothing else, so that a developer can find the ID of a test chat they
        mean to list. At most once an hour for a conversation."""
        if self._unlisted.due(conversation_id):
            emit("unlisted", conversation=conversation_id)
