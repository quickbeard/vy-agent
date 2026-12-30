"""Vy's log: one JSON line for each event, with listed fields only.

Nothing Vy logs may hold a message's text, a name, an email address, a token or a secret
(spec 002, FR-028; constitution principle VI). So a line may carry only the fields listed in
`specs/002-bot-foundation/contracts/logs-and-counts.md`, none of which is text a person wrote. A
field outside the list is dropped when Vy runs and fails the tests, so that a new field is a
reviewed change to the list.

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

# The fields a line may carry (contracts/logs-and-counts.md, "Fields").
FIELDS = frozenset(
    {
        *("at", "level", "event", "pod"),
        *("activity", "conversation", "requester", "type", "outcome", "command"),
        *("ack_ms", "reply_ms", "delay_ms"),
        *("envelope", "connection", "region"),
        *("cause", "error", "code", "silent_s"),
        *("role", "stop", "waited_s", "forced", "taker"),
        *("setting", "host", "state"),
        *("count", "frames", "longest_s", "seconds"),
        *("fields", "has_mentions"),
        *("logger", "where", "counts"),
    }
)

_HOST = re.compile(r"[a-z0-9.-]{1,253}")
_TYPE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.]{0,119}")
_WORD = re.compile(r"[a-z][a-z0-9_]{0,39}")
_LOGGER = re.compile(r"[A-Za-z0-9_.]{1,120}")
_WHERE = re.compile(r"[A-Za-z0-9_.]{1,120}:\d{1,7}")
# Fields whose values have a form of their own, so that none can carry free text.
_FORMS = {"host": _HOST, "error": _TYPE_NAME, "cause": _WORD, "logger": _LOGGER, "where": _WHERE}


class UnlistedFieldError(Exception):
    """A log line was given a field, or a value, that the contract does not list."""


def _allowed(name: str, value: object) -> bool:
    if name not in FIELDS:
        return False
    if name in _FORMS:
        return isinstance(value, str) and _FORMS[name].fullmatch(value) is not None
    if name == "fields":
        return isinstance(value, (list, tuple)) and all(isinstance(item, str) for item in value)
    if name == "counts":
        return isinstance(value, Mapping) and all(
            isinstance(key, str) and isinstance(number, (int, float))
            for key, number in value.items()
        )
    return value is None or isinstance(value, (str, int, float, bool))


class _OnlyListedFields:
    """Keeps a line's listed fields. In strict mode, as the tests run it, any other raises."""

    def __init__(self, *, strict: bool) -> None:
        self.strict = strict

    def __call__(self, logger: WrappedLogger, method: str, event: EventDict) -> EventDict:
        del logger, method
        kept: EventDict = {}
        for name, value in event.items():
            if _allowed(name, value):
                kept[name] = value
            elif self.strict:
                raise UnlistedFieldError(name)
        return kept


def _ordered(logger: WrappedLogger, method: str, event: EventDict) -> EventDict:
    """When, how serious and what first, then the rest by name: a line reads the same every time."""
    del logger, method
    first = {name: event[name] for name in ("at", "level", "event", "pod") if name in event}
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
    """A library's error as one line: its logger's name and the exception's type, no message."""

    def emit(self, record: logging.LogRecord) -> None:
        error = record.exc_info[1] if record.exc_info else None
        # A line that can't be written must not reach the library that logged: it would fail
        # the library's own work, and `logging` would print the record, message and all.
        with contextlib.suppress(Exception):
            emit(
                "library_error",
                level="error",
                logger=record.name if _LOGGER.fullmatch(record.name) else None,
                error=type(error).__name__ if error is not None else None,
            )


def configure_logging(
    *,
    level: str = "info",
    pod: str | None = None,
    stream: TextIO | None = None,
    strict: bool = False,
) -> None:
    """Sets up Vy's log, and takes over Python's `logging` and warnings for the libraries.

    `strict` makes a field outside the list raise; the tests run that way.
    """
    structlog.reset_defaults()
    structlog.contextvars.clear_contextvars()
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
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
    if pod is not None:
        structlog.contextvars.bind_contextvars(pod=pod)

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
    other, and where Python could not raise it at all."""

    def unhandled(
        kind: type[BaseException], error: BaseException, trace: types.TracebackType | None
    ) -> None:
        del error
        if issubclass(kind, KeyboardInterrupt):
            return
        emit("unhandled", level="error", error=kind.__name__, where=where_raised(trace))

    def unhandled_in_thread(args: threading.ExceptHookArgs) -> None:
        emit(
            "unhandled",
            level="error",
            error=args.exc_type.__name__,
            where=where_raised(args.exc_traceback),
        )

    def unraisable(args: Any) -> None:
        # An exception Python could not raise, as in a finalizer: by default its message is printed.
        kind = args.exc_type.__name__ if args.exc_type is not None else None
        emit("unhandled", level="error", error=kind, where=where_raised(args.exc_traceback))

    sys.excepthook = unhandled
    threading.excepthook = unhandled_in_thread
    sys.unraisablehook = unraisable


class Events:
    """Vy's log as the core sees it: an event's name and its listed fields."""

    def emit(self, event: str, **fields: object) -> None:
        level = fields.pop("level", "info")
        emit(event, level=str(level), **fields)
