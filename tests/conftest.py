"""What every test shares: Vy's log, captured, with a field outside the contract's list an error."""

import io
import json
import logging
import warnings
from collections.abc import Iterator

import pytest
import structlog

from vy_agent.observability.logging import configure_logging


class CapturedLog:
    """The lines Vy wrote during a test, as text and as parsed JSON."""

    def __init__(self, stream: io.StringIO) -> None:
        self._stream = stream

    @property
    def text(self) -> str:
        return self._stream.getvalue()

    @property
    def lines(self) -> list[dict[str, object]]:
        return [json.loads(line) for line in self.text.splitlines() if line.strip()]

    def events(self, name: str) -> list[dict[str, object]]:
        return [line for line in self.lines if line["event"] == name]


@pytest.fixture(autouse=True)
def log() -> Iterator[CapturedLog]:
    """Vy's log for one test, strict: a field outside the list raises (contracts/logs-and-counts.md)."""
    stream = io.StringIO()
    configure_logging(level="debug", pod="test-pod", stream=stream, strict=True)
    yield CapturedLog(stream)
    structlog.reset_defaults()
    structlog.contextvars.clear_contextvars()
    logging.captureWarnings(False)
    warnings.resetwarnings()
