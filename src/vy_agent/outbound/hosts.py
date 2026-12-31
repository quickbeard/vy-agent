"""The hosts Vy may call, and which token goes to which.

Vy makes outbound calls only to allowed hosts, and sends a credential only to the host it was
issued for (spec 002, FR-019; research.md, R6). Each outbound client is bound to one set of hosts
and the tokens that may go there. A call outside its set is refused before it is sent: it is
counted, the host is named in the log at most once an hour, and no token leaves Vy.

The reply address of an activity is checked the same way before any reply.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import urlsplit

from vy_agent.core.ports import Counts, Events
from vy_agent.settings import REGIONS, Settings, is_host_name, is_loopback

SIGN_IN_HOST = "login.microsoftonline.com"
GRAPH_HOST = "graph.microsoft.com"
NEGOTIATE_DOMAIN = "botapi.skype.com"
# Azure SignalR Service's own domain, where any Azure customer can create a name. What bounds a
# host of this ending is that Microsoft's negotiate answer named it, and that only the token that
# answer issued is sent there (research.md, R6).
SIGNALR_ENDING = ".service.signalr.net"
LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})
NAMED_EVERY_SECONDS = 3600.0
NAMED_AT_MOST = 256


class Token(StrEnum):
    """The credentials Vy holds. Each goes to its own hosts and no others."""

    CLIENT_SECRET = "client_secret"  # noqa: S105 - a credential's kind, not a credential
    BOT = "bot"
    GRAPH = "graph"
    SOCKET_ACCESS = "socket_access"


@dataclass(frozen=True, slots=True)
class HostSet:
    """One client's hosts, and the tokens that may be sent to them."""

    client: str
    exact: frozenset[str]
    tokens: frozenset[Token]
    endings: tuple[str, ...] = ()

    def allows(self, host: str | None) -> bool:
        if not host:
            return False
        host = host.lower()
        return host in self.exact or any(
            host.endswith(ending) and len(host) > len(ending) for ending in self.endings
        )

    def carries(self, token: Token) -> bool:
        return token in self.tokens


SIGN_IN = HostSet("sign_in", frozenset({SIGN_IN_HOST}), frozenset({Token.CLIENT_SECRET}))
GRAPH = HostSet("graph", frozenset({GRAPH_HOST}), frozenset({Token.GRAPH}))
NEGOTIATE = HostSet(
    "negotiate",
    frozenset(f"{region}.{NEGOTIATE_DOMAIN}" for region in REGIONS),
    frozenset({Token.BOT}),
)
SIGNALR = HostSet("signalr", frozenset(), frozenset({Token.SOCKET_ACCESS}), (SIGNALR_ENDING,))


def reply_hosts(settings: Settings) -> HostSet:
    """The hosts Vy may reply to: the deployment's list, or loopback alone in the local mode."""
    names = LOOPBACK_NAMES if settings.local_mode else frozenset(settings.reply_hosts)
    return HostSet("reply", names, frozenset() if settings.local_mode else frozenset({Token.BOT}))


class RefusedCallError(Exception):
    """Vy refused an outbound call before sending it. The host's name is not in the message."""

    def __init__(self, client: str) -> None:
        super().__init__(client)
        self.client = client


class CallGuard:
    """Refuses a call outside a client's hosts, counts it, and names the host once an hour."""

    def __init__(
        self, *, counts: Counts, events: Events, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._counts = counts
        self._events = events
        self._clock = clock
        self._named: dict[str, float] = {}

    def refuse(self, hosts: HostSet, host: str | None) -> RefusedCallError:
        """Records a refusal and returns the error to raise."""
        self._counts.add("refused_calls")
        name = (host or "").lower()
        now = self._clock()
        if (
            is_host_name(name)
            and now - self._named.get(name, -NAMED_EVERY_SECONDS) >= NAMED_EVERY_SECONDS
        ):
            if len(self._named) >= NAMED_AT_MOST:
                del self._named[next(iter(self._named))]
            self._named[name] = now
            self._events.emit("refused_call", level="warning", host=name)
        return RefusedCallError(hosts.client)

    def check(self, hosts: HostSet, host: str | None, token: Token | None = None) -> None:
        """Raises RefusedCallError unless `host` is one of the client's, and `token` one it carries."""
        if not hosts.allows(host) or (token is not None and not hosts.carries(token)):
            raise self.refuse(hosts, host)

    def reply_address(self, address: str | None, hosts: HostSet, *, local_mode: bool) -> str:
        """The host of an activity's reply address, once the address has passed every rule: the
        scheme is `https`, it carries no user information, no query and no fragment, its port is
        absent or 443, and its host is one of the reply hosts exactly. In the local mode the
        hosts are loopback, and `http` and any port are allowed for them alone."""
        text = address or ""
        try:
            parts = urlsplit(text)
            host, port = parts.hostname, parts.port
        except ValueError:
            raise self.refuse(hosts, None) from None
        schemes = {"http", "https"} if local_mode else {"https"}
        plain = parts.scheme in schemes and not parts.username and not parts.password
        # No reply service's address has a query or a fragment, and the path of a reply is
        # joined to this address: neither is let near that join.
        plain = plain and "?" not in text and "#" not in text
        port_allowed = port in (None, 443) or (local_mode and is_loopback(host or ""))
        if not (plain and port_allowed and hosts.allows(host)):
            raise self.refuse(hosts, host)
        return (host or "").lower()
