"""The certificate authorities Vy trusts for Microsoft's hosts, and the check it makes at start.

Vy verifies every Microsoft host it sends a credential to against a list of public authorities
that ships with it, the `certifi` package at the version `uv.lock` pins, whatever trust settings
its environment carries (spec 002, FR-020; research.md, R7). A network that inspects traffic to
these hosts presents a certificate that no public authority issued, and Vy would otherwise hand
its credentials to it.

A certificate that does not verify stops Vy and names the host. A host that can't be reached is
another matter: it is reported, and it holds a pod back only when the pod needs that host.
"""

import asyncio
import functools
import os
import socket
import ssl
import sys
from dataclasses import dataclass

import certifi

from vy_agent.core.ports import Events

CHECK_SECONDS = 10.0


class UntrustedCertificateError(Exception):
    """A host's certificate did not verify against the bundled authorities."""

    def __init__(self, host: str) -> None:
        super().__init__(host)
        self.host = host


def forget_key_log() -> None:
    """Takes `SSLKEYLOGFILE` out of this process's environment.

    It is not a trust setting, and a TLS context reads it all the same: with it set, the context
    writes every session's keys to the file it names, and whoever reads that file reads what Vy
    sent, its credentials included. Vy calls this at start and before it builds a context, so
    that a client whose context Vy does not build, the store's, finds no such variable either.
    """
    os.environ.pop("SSLKEYLOGFILE", None)


@functools.cache
def tls_context() -> ssl.SSLContext:
    """The one TLS context of Vy's clients for Microsoft's hosts: the bundled authorities and no
    others. Given a file, Python loads neither the system's store nor what `SSL_CERT_FILE` names."""
    forget_key_log()
    return ssl.create_default_context(cafile=certifi.where())


def keepalive_options() -> list[tuple[int, int, int]]:
    """Socket options that make the system notice a connection that died without a word
    (research note, finding 1), as far as the platform has them."""
    options = [(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)]
    # macOS has the idle time under another name. Without it a connection there is first probed
    # after the system's two hours.
    idle = "TCP_KEEPALIVE" if sys.platform == "darwin" else "TCP_KEEPIDLE"
    for name, value in ((idle, 20), ("TCP_KEEPINTVL", 10), ("TCP_KEEPCNT", 2)):
        constant = getattr(socket, name, None)
        if constant is not None:
            options.append((socket.IPPROTO_TCP, constant, value))
    return options


def set_keepalive(connection: socket.socket) -> None:
    """Sets what `keepalive_options` gives; an option the platform refuses is left out."""
    for level, option, value in keepalive_options():
        try:
            connection.setsockopt(level, option, value)
        except OSError:
            continue


@dataclass(frozen=True, slots=True)
class StartCheck:
    """What the check at start found: the hosts it could not reach. None failed its certificate,
    or the check would have raised."""

    unreachable: tuple[str, ...] = ()


async def check_host(
    host: str,
    port: int = 443,
    *,
    context: ssl.SSLContext | None = None,
    seconds: float = CHECK_SECONDS,
) -> bool:
    """Opens a TLS connection to a host and sends nothing. Returns whether the host was reached;
    raises UntrustedCertificateError when its certificate does not verify."""
    try:
        async with asyncio.timeout(seconds):
            _, writer = await asyncio.open_connection(
                host, port, ssl=context or tls_context(), server_hostname=host
            )
    except ssl.SSLCertVerificationError:
        raise UntrustedCertificateError(host) from None
    except (OSError, TimeoutError):
        # Refused, no route, no address, a handshake that never ends: a state, not a verdict.
        return False
    writer.close()
    try:
        async with asyncio.timeout(seconds):
            await writer.wait_closed()
    except (OSError, TimeoutError):
        pass
    return True


async def check_hosts(
    hosts: tuple[str, ...],
    *,
    events: Events,
    port: int = 443,
    context: ssl.SSLContext | None = None,
    seconds: float = CHECK_SECONDS,
) -> StartCheck:
    """Checks every host together. Raises UntrustedCertificateError for the first, by name, whose
    certificate does not verify; returns those it could not reach."""

    async def one(host: str) -> tuple[str, bool | UntrustedCertificateError]:
        try:
            return host, await check_host(host, port, context=context, seconds=seconds)
        except UntrustedCertificateError as failed:
            return host, failed

    results = await asyncio.gather(*(one(host) for host in hosts))
    failed = sorted(
        host for host, result in results if isinstance(result, UntrustedCertificateError)
    )
    unreachable = tuple(sorted(host for host, result in results if result is False))
    for host in failed:
        events.emit("certificate_failed", level="error", host=host)
    for host in unreachable:
        events.emit("host_unreachable", level="warning", host=host)
    if failed:
        raise UntrustedCertificateError(failed[0])
    return StartCheck(unreachable)
