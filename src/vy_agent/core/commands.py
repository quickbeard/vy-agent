"""The registry of commands, the router, and Vy's fixed lines (spec 002, FR-007, FR-008;
contracts/commands.md).

A feature adds a command by registering a handler here, in the composition root, before Vy takes
an activity. It touches nothing of delivery, the guards or deduplication.

The router matches one word, the first of the cleaned text, against the registered names without
regard to case, and passes the rest to the handler unparsed. It guesses nothing: a word that is
not a registered name gets the fixed line that lists the names.
"""

import re
from dataclasses import dataclass

from vy_agent.core.ports import Handler

# A name is a lower-case word of letters, digits and underscores that starts with a letter, at
# most 40: the log and the counts take a command's name in that form only
# (contracts/logs-and-counts.md), so one of another form would be lost from its `request` line.
_NAME = re.compile(r"[a-z][a-z0-9_]{0,39}")

# Vy's fixed lines in this feature (contracts/commands.md). Each is short, in English, and
# carries nothing of a message.
DECLINED_LINE = "Vy is switched off for now. Please try again later."
FAILED_LINE = "Something went wrong on my side. Please try again."
TOO_LONG_LINE = "That message is too long for me to handle."
BUSY_LINE = "I'm busy right now. Please try again in a moment."
_NO_COMMAND = "I don't know that command."


def no_command_line(names: tuple[str, ...]) -> str:
    """The line for a message that named no command: it lists the names Vy has."""
    return f"{_NO_COMMAND} I can do: {', '.join(names)}." if names else _NO_COMMAND


class CommandError(Exception):
    """A command could not be registered. It is an error at start, and shows no name."""


@dataclass(frozen=True, slots=True)
class Route:
    """The command a text selects, and the text after the command word."""

    name: str
    handler: Handler
    rest: str


class Registry:
    """The commands Vy has. It implements the core's `Commands` interface."""

    def __init__(self) -> None:
        self._handlers: dict[str, Handler] = {}

    def register(self, name: str, handler: Handler) -> None:
        """Adds a command. A name of another form, or one registered before, is an error."""
        if _NAME.fullmatch(name) is None:
            raise CommandError("a command's name must be a lower-case word, at most 40")
        if name in self._handlers:
            raise CommandError("a command's name is registered once")
        self._handlers[name] = handler

    @property
    def names(self) -> tuple[str, ...]:
        """The registered names, in one order whatever the order of registration."""
        return tuple(sorted(self._handlers))

    def route(self, text: str) -> Route | None:
        """The command the first word of `text` names, or None. Nothing is guessed."""
        words = text.split(maxsplit=1)
        if not words:
            return None
        # A name is ASCII, so a word that is not can't be one: lower-casing must not turn a
        # letter of another alphabet into one of a name's.
        name = words[0].lower() if words[0].isascii() else ""
        handler = self._handlers.get(name)
        if handler is None:
            return None
        return Route(name=name, handler=handler, rest=words[1] if len(words) > 1 else "")
