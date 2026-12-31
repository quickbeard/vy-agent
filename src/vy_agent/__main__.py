"""Vy's entry point: `vy-agent`, or `python -m vy_agent`.

Subcommands:

    vy-agent            run Vy (the same as `vy-agent run`)
    vy-agent probe      ask the health listener of this container (spec 002, phase 5)
    vy-agent manifest   fill the Teams app manifest from the settings (spec 002, phase 7)

`run` reads and checks the settings, then serves until it is told to stop. A setting that is
missing or invalid stops it with one line for each, which names the setting and its rule and
never a value. So does a setting that asks for a part of Vy that is not built yet: until phase 4
of spec 002 Vy runs in the local mode alone, with no credentials and on loopback only. That mode
is for a developer's machine, and in a cluster Vy refuses to start in it (FR-018).
"""

import argparse
import asyncio
import sys
from collections.abc import Sequence

from vy_agent.app import not_built_yet, refused_here, serve
from vy_agent.delivery.http.server import CantListenError
from vy_agent.observability.logging import configure_logging, emit, install_exception_hooks
from vy_agent.outbound.trust import forget_key_log
from vy_agent.pod import new_pod_id
from vy_agent.settings import SERVICE_HINT, SettingsError, in_cluster, load_settings, log_name

REFUSED_TO_START = 2
NOT_BUILT_YET = 3
CANT_LISTEN = (
    "VY_HTTP_HOST, VY_HTTP_PORT: the messaging endpoint can't listen on this address; "
    "another process may hold the port"
)


def run(env_file: str | None = ".env") -> int:
    """Starts Vy. Returns the process's exit code."""
    pod = new_pod_id()
    forget_key_log()
    # The log and the exception hooks come before the settings are read. The lines that read the
    # settings are the lines that hold every secret, and an exception there that nothing handled
    # would otherwise go to Python's own hook, message and all.
    configure_logging(pod=pod)
    install_exception_hooks()
    try:
        settings = load_settings(env_file)
    except SettingsError as error:
        # These lines are written before the profile is known, so they carry the pod alone.
        for line in error.lines:
            emit("refused_to_start", level="error", setting=log_name(line.partition(":")[0]))
            print(line, file=sys.stderr)  # noqa: T201 - what an operator reads first
        if in_cluster():
            print(SERVICE_HINT, file=sys.stderr)  # noqa: T201 - where a name nobody set comes from
        return REFUSED_TO_START
    configure_logging(level=settings.log_level, pod=pod, profile=settings.profile)
    refused = refused_here(settings)
    if refused is not None:
        setting, reason = refused
        emit("refused_to_start", level="error", setting=setting)
        print(f"{setting}: {reason}", file=sys.stderr)  # noqa: T201 - what an operator reads first
        return REFUSED_TO_START
    missing = not_built_yet(settings)
    if missing is not None:
        setting, reason = missing
        emit("refused_to_start", level="error", setting=setting)
        print(f"{setting}: {reason}", file=sys.stderr)  # noqa: T201 - what an operator reads first
        return NOT_BUILT_YET
    try:
        asyncio.run(serve(settings))
    except CantListenError:
        # The address could not be bound. The log has the line already; this is for a person.
        # Any other error that leaves `serve`, at the start, while it serves or at the stop,
        # is not this one and goes to the exception hook.
        print(CANT_LISTEN, file=sys.stderr)  # noqa: T201 - what an operator reads first
        return REFUSED_TO_START
    return 0


def main(argv: Sequence[str] | None = None, *, env_file: str | None = ".env") -> int:
    parser = argparse.ArgumentParser(
        prog="vy-agent", description="Vy, an assistant for Microsoft Teams."
    )
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("run", help="run Vy (the default)")
    probe = commands.add_parser("probe", help="ask the health listener of this container")
    probe.add_argument("question", choices=["live", "ready"])
    commands.add_parser("manifest", help="fill the Teams app manifest from the settings")
    arguments = parser.parse_args(argv)
    if arguments.command in ("probe", "manifest"):
        print(f"vy-agent {arguments.command}: not built yet", file=sys.stderr)  # noqa: T201 - a command's answer
        return NOT_BUILT_YET
    return run(env_file)


if __name__ == "__main__":
    sys.exit(main())
