"""The registry of commands and the router (FR-007, FR-008; contracts/commands.md)."""

import pytest

from vy_agent.core.commands import (
    BUSY_LINE,
    DECLINED_LINE,
    FAILED_LINE,
    TOO_LONG_LINE,
    CommandError,
    Registry,
    no_command_line,
)
from vy_agent.core.inbound import Request
from vy_agent.core.ports import Commands, Replier


async def _echo(request: Request, replier: Replier) -> None:
    await replier.send(request.text)


async def _read(request: Request, replier: Replier) -> None:
    await replier.send("read")


def _registry() -> Registry:
    registry = Registry()
    registry.register("echo", _echo)
    registry.register("read", _read)
    return registry


def test_the_registry_is_where_a_feature_registers_a_command() -> None:
    commands: Commands = Registry()  # the interface a feature is written against
    commands.register("echo", _echo)


def test_the_first_word_selects_the_command_and_the_rest_is_passed_unparsed() -> None:
    route = _registry().route("echo hello,  world -- <b>as typed</b>")
    assert route is not None
    assert (route.name, route.handler) == ("echo", _echo)
    assert route.rest == "hello,  world -- <b>as typed</b>"


def test_a_command_with_nothing_after_it_has_an_empty_rest() -> None:
    route = _registry().route("read")
    assert route is not None
    assert (route.name, route.rest) == ("read", "")


@pytest.mark.parametrize("word", ["ECHO", "Echo", "eChO"])
def test_a_name_is_matched_without_regard_to_case(word: str) -> None:
    route = _registry().route(f"{word} Hello")
    assert route is not None
    assert (route.name, route.rest) == ("echo", "Hello")


def test_white_space_of_any_kind_ends_the_word() -> None:
    route = _registry().route("echo\n\thello\nthere")
    assert route is not None
    assert route.rest == "hello\nthere"


@pytest.mark.parametrize(
    "text",
    [
        "ech hello",  # a name's start
        "echoo hello",  # a name and more
        "echo! hello",  # a name with a mark on it
        "\uff45\uff43\uff48\uff4f hello",  # another alphabet's letters that look the same
        "please echo hello",  # the name, but not first
        "hello",
        "",
    ],
)
def test_nothing_is_guessed(text: str) -> None:
    assert _registry().route(text) is None


def test_a_name_registered_twice_is_an_error() -> None:
    registry = _registry()
    with pytest.raises(CommandError):
        registry.register("echo", _read)
    # The first registration stands.
    route = registry.route("echo hello")
    assert route is not None
    assert route.handler is _echo


@pytest.mark.parametrize(
    "name",
    [
        "",
        "two words",
        "Echo",  # not lower case
        "9lives",  # does not start with a letter
        "say-it",
        "écho",
        "echo\n",
        "a" * 41,
    ],
)
def test_a_name_of_another_form_is_an_error(name: str) -> None:
    # The log and the counts take a command's name as a lower-case word of letters, digits
    # and underscores, at most 40: one of another form would be lost from its `request` line.
    with pytest.raises(CommandError):
        Registry().register(name, _echo)


def test_a_name_of_the_forms_longest_and_plainest_is_taken() -> None:
    registry = Registry()
    registry.register("a" * 40, _echo)
    registry.register("read_2", _read)
    assert registry.names == ("a" * 40, "read_2")


def test_an_error_at_registration_does_not_show_the_name() -> None:
    # A name comes from Vy's own code, but an error's text is not the place to trust that.
    with pytest.raises(CommandError) as caught:
        Registry().register("made up marker", _echo)
    assert "marker" not in str(caught.value)


def test_the_names_are_listed_in_one_order_however_they_were_registered() -> None:
    registry = Registry()
    registry.register("read", _read)
    registry.register("echo", _echo)
    assert registry.names == ("echo", "read")


def test_an_unknown_word_gets_the_line_that_lists_the_names() -> None:
    line = no_command_line(_registry().names)
    assert line == "I don't know that command. I can do: echo, read."


def test_with_no_command_at_all_the_line_lists_none() -> None:
    # As production in this feature, whose two commands are diagnostic.
    assert no_command_line(Registry().names) == "I don't know that command."


def test_every_fixed_line_is_short_and_one_line() -> None:
    lines = [
        no_command_line(_registry().names),
        DECLINED_LINE,
        FAILED_LINE,
        TOO_LONG_LINE,
        BUSY_LINE,
    ]
    assert len(set(lines)) == len(lines)
    for line in lines:
        assert 0 < len(line) <= 120
        assert "\n" not in line
