"""Vy's settings: every `VY_*` environment variable, read once at start and checked.

One class reads them all (spec 002, FR-023). A missing or invalid setting stops Vy with one line
for each, which names the setting and the rule it broke and never a value, since a value can be a
secret. The rules are those of `specs/002-bot-foundation/contracts/settings.md`.

No setting switches off authentication, the tenant check, the host list, certificate verification
or the allowed-conversations guard (FR-024). The local mode is not a setting either: it is the
state of having none of the bot's three credentials (FR-018).
"""

import ipaddress
import re
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# The regions Teams offers for socket mode. The copied transport has the same list, and a test of
# the socket path holds the two equal.
REGIONS: tuple[str, ...] = ("amer", "emea", "apac")

# The socket path's stop, beyond its settings: how long a stopping pod waits for a renewal that is
# already under way, the margin kept back of the grace period, and how often a pod that holds
# connections renews its record (research.md, R15).
RENEWAL_WAIT_SECONDS = 5.0
STOP_MARGIN_SECONDS = 5.0
HEARTBEAT_SECONDS = 5.0

_HOST_NAME = re.compile(
    r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*"
)
_LOOPBACK_NAMES = {"localhost"}
_GUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


class SettingsError(Exception):
    """Vy can't start with these settings. Each line names a setting and its rule, never a value."""

    def __init__(self, lines: list[str]) -> None:
        super().__init__("; ".join(lines))
        self.lines = lines


def is_loopback(host: str) -> bool:
    """Whether a host is this machine alone: a loopback address, or the name `localhost`."""
    if host.lower() in _LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def is_host_name(host: str) -> bool:
    """A host by its name alone: lower case, letters, digits, dots and hyphens, at most 253."""
    return len(host) <= 253 and _HOST_NAME.fullmatch(host) is not None


def _split(value: object) -> object:
    """A comma-separated setting as a tuple, without empty items or surrounding spaces."""
    if isinstance(value, str):
        return tuple(item.strip() for item in value.split(",") if item.strip())
    return value


Items = Annotated[tuple[str, ...], NoDecode]


class Settings(BaseSettings):
    """Every setting of Vy, as its deployment gave it. Build one with `load_settings`."""

    model_config = SettingsConfigDict(
        env_prefix="VY_",
        # A setting left empty, as `.env.example` leaves the credentials, is one that is not set.
        env_ignore_empty=True,
        # The LLM settings of spec 003 are in the same file and are not this class's.
        extra="ignore",
        frozen=True,
    )

    # --- identity and environment
    environment: Literal["development", "staging", "production"] = "development"
    delivery: Literal["http", "socket"] = "http"
    client_id: str = ""
    tenant_id: str = ""
    client_secret: SecretStr = SecretStr("")
    allowed_conversations: Items = ()

    # --- listening
    http_host: str = "127.0.0.1"
    http_port: int = Field(default=3978, ge=1, le=65535)
    health_host: str = "127.0.0.1"
    health_port: int = Field(default=8080, ge=1, le=65535)
    http_drain_seconds: float = Field(default=10, ge=0)
    stop_grace_seconds: float | None = Field(default=None, gt=0)

    # --- guards and limits
    reply_hosts: Items = ("smba.trafficmanager.net",)
    decline_file: Path | None = None
    decline_poll_seconds: float = Field(default=15, ge=1, le=60)
    max_activity_bytes: int = Field(default=262_144, gt=0)
    max_text_chars: int = Field(default=4000, gt=0)
    handler_seconds: float = Field(default=60, gt=0)
    max_in_flight: int = Field(default=32, gt=0)

    # --- shared state
    state_url: SecretStr = SecretStr("")
    state_ca_file: Path | None = None
    state_prefix: str = Field(default="vy", pattern=r"^[a-z0-9][a-z0-9_-]{0,31}$")
    dedup_ttl_seconds: float = Field(default=600, gt=0)
    update_window_seconds: float = Field(default=5, gt=0)

    # --- the socket path
    socket_regions_required: Items = REGIONS
    socket_silence_seconds: float = Field(default=30, gt=0)
    socket_hold_limit: int = Field(default=16, gt=0)
    socket_standby_seconds: float = Field(default=90, gt=0)
    socket_taker_wait_seconds: float = Field(default=15, gt=0)
    socket_take_seconds: float = Field(default=15, gt=0)
    socket_quiet_seconds: float = Field(default=5, gt=0)
    socket_quiet_limit_seconds: float = Field(default=20, gt=0)
    socket_record_seconds: float = Field(default=20, gt=0)
    socket_untaken_seconds: float = Field(default=120, gt=0)
    socket_untaken_wait_seconds: float = Field(default=20, gt=0)
    socket_frames_seconds: float = Field(default=600, gt=0)

    # --- observing
    log_level: Literal["debug", "info", "warning", "error"] = "info"
    counts_seconds: float = Field(default=60, gt=0)

    @field_validator(
        "allowed_conversations", "reply_hosts", "socket_regions_required", mode="before"
    )
    @classmethod
    def _comma_separated(cls, value: object) -> object:
        return _split(value)

    @field_validator("client_id", "tenant_id", mode="before")
    @classmethod
    def _in_lower_case(cls, value: object) -> object:
        # Vy compares these with what an activity and a token carry, which is lower case.
        return value.strip().lower() if isinstance(value, str) else value

    @property
    def local_mode(self) -> bool:
        """No bot credentials at all: unauthenticated, on loopback only (FR-018)."""
        return not (self.client_id or self.tenant_id or self.client_secret.get_secret_value())

    @property
    def production(self) -> bool:
        return self.environment == "production"

    @property
    def grace_seconds(self) -> float:
        """The pod's termination grace period: as set, or the default of its delivery path."""
        if self.stop_grace_seconds is not None:
            return self.stop_grace_seconds
        return self.socket_stop_seconds + STOP_MARGIN_SECONDS if self.delivery == "socket" else 30.0

    @property
    def socket_stop_seconds(self) -> float:
        """The longest a stop on the socket path takes, with its margin (research.md, R15)."""
        return (
            self.socket_taker_wait_seconds
            + RENEWAL_WAIT_SECONDS
            + self.socket_take_seconds
            + self.socket_quiet_limit_seconds
            + STOP_MARGIN_SECONDS
        )


# What each setting must be, for the line that names it. A rule holds no value.
_RULES = {
    "environment": "must be development, staging or production",
    "delivery": "must be http or socket",
    "http_port": "must be a port, 1 to 65535",
    "health_port": "must be a port, 1 to 65535",
    "decline_poll_seconds": "must be 1 to 60 seconds",
    "state_prefix": "must be lower-case letters, digits, hyphens or underscores, at most 32",
    "log_level": "must be debug, info, warning or error",
}


def _name(field: str) -> str:
    return "VY_" + field.upper()


def _from_validation(error: ValidationError) -> list[str]:
    """One line for each setting pydantic refused: its name and its rule, never what was given."""
    lines = []
    for detail in error.errors(include_input=False, include_url=False, include_context=False):
        field = str(detail["loc"][0]) if detail["loc"] else "?"
        lines.append(f"{_name(field)}: {_RULES.get(field, 'must be a valid value of its kind')}")
    return sorted(set(lines))


def _check_state_url(settings: Settings, lines: list[str]) -> None:
    url = settings.state_url.get_secret_value()
    if not url:
        if settings.environment != "development":
            lines.append("VY_STATE_URL: required unless the environment is development")
        return
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError:
        lines.append("VY_STATE_URL: must be a Redis URL")
        return
    del port  # read only to refuse a port that is not a number
    if parts.scheme not in {"redis", "rediss"} or not host:
        lines.append("VY_STATE_URL: must be a Redis URL")
        return
    if parts.query or parts.fragment or "?" in url or "#" in url:
        # The client reads options from a query string, and they override Vy's (FR-024).
        lines.append("VY_STATE_URL: must carry no query string or fragment")
    database = parts.path.removeprefix("/")
    if database and not (database.isascii() and database.isdigit()):
        lines.append("VY_STATE_URL: must end with no path, or with a database's number")
    if not is_loopback(host):
        if parts.scheme != "rediss":
            lines.append("VY_STATE_URL: must use rediss:// except to a loopback host")
        if not parts.password:
            lines.append("VY_STATE_URL: must carry credentials except to a loopback host")


def _check(settings: Settings) -> list[str]:
    """Every rule that needs more than one setting, or more than a type. Returns the lines."""
    lines: list[str] = []
    secret = settings.client_secret.get_secret_value()
    credentials = {
        "client_id": settings.client_id,
        "tenant_id": settings.tenant_id,
        "client_secret": secret,
    }
    if not settings.local_mode:
        lines.extend(
            f"{_name(field)}: required, since the bot's credentials are all three or none"
            for field, value in credentials.items()
            if not value
        )
    # The sign-in service takes a tenant by its domain name as well, and Vy would sign in. The
    # tenant check compares this setting with the ID every activity carries, and would refuse
    # them all: a deployment that looks healthy and answers nothing.
    if settings.tenant_id and not _GUID.fullmatch(settings.tenant_id):
        lines.append("VY_TENANT_ID: must be the tenant's ID, a GUID, and not its domain name")
    if settings.client_id and not _GUID.fullmatch(settings.client_id):
        lines.append("VY_CLIENT_ID: must be the application's ID, a GUID")

    if settings.local_mode:
        if settings.production:
            lines.append("VY_ENVIRONMENT: production needs the bot's credentials (VY_CLIENT_ID)")
        if settings.delivery == "socket":
            lines.append("VY_DELIVERY: socket needs the bot's credentials (VY_CLIENT_ID)")
        lines.extend(
            f"{_name(field)}: must be a loopback address while no bot credentials are set"
            for field in ("http_host", "health_host")
            if not is_loopback(getattr(settings, field))
        )
    elif settings.production:
        if settings.allowed_conversations:
            lines.append(
                "VY_ALLOWED_CONVERSATIONS: must be empty when VY_ENVIRONMENT is production. A "
                "production bot takes no list; a bot meant for development needs its "
                "environment changed, not its list emptied"
            )
    elif not settings.allowed_conversations:
        lines.append("VY_ALLOWED_CONVERSATIONS: required unless the environment is production")

    if any(re.search(r"[\s*?]", item) for item in settings.allowed_conversations):
        lines.append("VY_ALLOWED_CONVERSATIONS: must be whole conversation IDs, with no wildcard")

    if not settings.reply_hosts or not all(map(is_host_name, settings.reply_hosts)):
        lines.append("VY_REPLY_HOSTS: must be exact host names, in lower case, and not empty")

    if settings.health_port == settings.http_port:
        lines.append("VY_HEALTH_PORT: must differ from VY_HTTP_PORT")

    if settings.decline_file is None and settings.environment != "development":
        lines.append("VY_DECLINE_FILE: required unless the environment is development")

    if settings.dedup_ttl_seconds < max(60.0, 10 * settings.update_window_seconds):
        lines.append(
            "VY_DEDUP_TTL_SECONDS: must be at least 60, and at least ten times "
            "VY_UPDATE_WINDOW_SECONDS"
        )

    _check_state_url(settings, lines)
    if settings.state_ca_file is not None and not settings.state_ca_file.is_file():
        lines.append("VY_STATE_CA_FILE: must name a file that exists")

    if settings.delivery == "socket":
        if settings.stop_grace_seconds is None:
            if settings.environment != "development":
                lines.append(
                    "VY_STOP_GRACE_SECONDS: required in socket mode unless the environment is "
                    "development, as the pod's termination grace period"
                )
        elif settings.stop_grace_seconds < settings.socket_stop_seconds:
            lines.append("VY_STOP_GRACE_SECONDS: must cover the socket path's waits and its margin")
        if settings.socket_record_seconds < 4 * HEARTBEAT_SECONDS:
            lines.append("VY_SOCKET_RECORD_SECONDS: must be at least four heartbeats, 20 seconds")
        required = settings.socket_regions_required
        if not required or not set(required) <= set(REGIONS):
            lines.append("VY_SOCKET_REGIONS_REQUIRED: must be regions Teams offers, and not empty")
    return lines


def load_settings(env_file: str | None = ".env") -> Settings:
    """Vy's settings from the environment, and from `env_file` where it exists.

    Raises SettingsError with one line for each setting that is missing or invalid.
    """
    try:
        settings = Settings(_env_file=env_file)  # pyright: ignore[reportCallIssue]  # pydantic-settings' own argument
    except ValidationError as error:
        raise SettingsError(_from_validation(error)) from None
    lines = _check(settings)
    if lines:
        raise SettingsError(lines)
    return settings
