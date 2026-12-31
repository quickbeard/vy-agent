"""Every rule of the settings contract (specs/002-bot-foundation/contracts/settings.md)."""

from pathlib import Path

import pytest

from vy_agent.settings import (
    REGIONS,
    Settings,
    SettingsError,
    in_cluster,
    is_host_name,
    is_loopback,
    load_settings,
    log_name,
)

SECRET = "made-up-secret-value"
BOT = {
    "VY_CLIENT_ID": "11111111-1111-1111-1111-111111111111",
    "VY_TENANT_ID": "22222222-2222-2222-2222-222222222222",
    "VY_CLIENT_SECRET": SECRET,
}
CHAT = "19:0123456789abcdef0123456789abcdef@thread.v2"
STORE = "rediss://vy:made-up-password@redis.example.test:6380/0"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """No setting of the developer's own shell or `.env` reaches a test."""
    import os

    for name in list(os.environ):
        if name.startswith("VY_"):
            monkeypatch.delenv(name)


def load(monkeypatch: pytest.MonkeyPatch, **env: str) -> Settings:
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return load_settings(env_file=None)


def refused(monkeypatch: pytest.MonkeyPatch, **env: str) -> list[str]:
    with pytest.raises(SettingsError) as caught:
        load(monkeypatch, **env)
    return caught.value.lines


def staging(decline: Path, **more: str) -> dict[str, str]:
    """A staging bot's settings that are valid as they stand."""
    return {
        **BOT,
        "VY_ENVIRONMENT": "staging",
        "VY_ALLOWED_CONVERSATIONS": CHAT,
        "VY_DECLINE_FILE": str(decline),
        "VY_STATE_URL": STORE,
        **more,
    }


@pytest.fixture
def decline(tmp_path: Path) -> Path:
    path = tmp_path / "decline"
    path.write_text("off\n")
    return path


# --- the defaults are the local mode


def test_no_settings_at_all_is_the_local_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load(monkeypatch)
    assert settings.local_mode
    assert settings.environment == "development"
    assert settings.delivery == "http"
    assert (settings.http_host, settings.http_port) == ("127.0.0.1", 3978)
    assert (settings.health_host, settings.health_port) == ("127.0.0.1", 8080)
    assert settings.reply_hosts == ("smba.trafficmanager.net",)
    assert settings.socket_regions_required == REGIONS
    assert settings.grace_seconds == 30


def test_a_setting_left_empty_is_not_set(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load(monkeypatch, VY_CLIENT_ID="", VY_HTTP_PORT="", VY_DECLINE_FILE="")
    assert settings.local_mode
    assert settings.http_port == 3978
    assert settings.decline_file is None


def test_settings_come_from_the_env_file_too(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("VY_HTTP_PORT=4000\nVY_LLM_PROVIDER=litellm\n")
    assert load_settings(env_file=str(env_file)).http_port == 4000


# --- the environment and the delivery path


@pytest.mark.parametrize("value", ["prod", "Production", "test", "dev"])
def test_an_environment_vy_does_not_know_stops_it(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    lines = refused(monkeypatch, VY_ENVIRONMENT=value)
    assert lines == ["VY_ENVIRONMENT: must be development, staging or production"]


def test_a_delivery_path_vy_does_not_know_stops_it(monkeypatch: pytest.MonkeyPatch) -> None:
    assert refused(monkeypatch, VY_DELIVERY="relay") == ["VY_DELIVERY: must be http or socket"]


# --- the credentials: all three, or none


@pytest.mark.parametrize("missing", sorted(BOT))
def test_one_credential_missing_names_it(monkeypatch: pytest.MonkeyPatch, missing: str) -> None:
    env = {name: value for name, value in BOT.items() if name != missing}
    lines = refused(monkeypatch, VY_ALLOWED_CONVERSATIONS=CHAT, **env)
    assert lines == [f"{missing}: required, since the bot's credentials are all three or none"]


def test_with_credentials_vy_is_not_in_the_local_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load(monkeypatch, VY_ALLOWED_CONVERSATIONS=CHAT, **BOT)
    assert not settings.local_mode
    assert settings.client_secret.get_secret_value() == SECRET


# --- the local mode's refusals


def test_the_local_mode_refuses_the_socket_path(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = refused(monkeypatch, VY_DELIVERY="socket")
    assert "VY_DELIVERY: socket needs the bot's credentials (VY_CLIENT_ID)" in lines


@pytest.mark.parametrize("setting", ["VY_HTTP_HOST", "VY_HEALTH_HOST"])
@pytest.mark.parametrize("address", ["0.0.0.0", "10.0.0.5", "vy.example.test"])  # noqa: S104 - a value under test
def test_the_local_mode_refuses_an_address_that_is_not_loopback(
    monkeypatch: pytest.MonkeyPatch, setting: str, address: str
) -> None:
    lines = refused(monkeypatch, **{setting: address})
    assert lines == [f"{setting}: must be a loopback address while no bot credentials are set"]


def test_the_local_mode_ignores_the_list(monkeypatch: pytest.MonkeyPatch) -> None:
    assert load(monkeypatch).allowed_conversations == ()
    assert load(monkeypatch, VY_ALLOWED_CONVERSATIONS=CHAT).local_mode


def test_production_is_never_the_local_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = refused(monkeypatch, VY_ENVIRONMENT="production")
    assert "VY_ENVIRONMENT: production needs the bot's credentials (VY_CLIENT_ID)" in lines


def test_with_credentials_any_address_is_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load(
        monkeypatch,
        VY_ALLOWED_CONVERSATIONS=CHAT,
        VY_HTTP_HOST="0.0.0.0",  # noqa: S104 - a value under test
        **BOT,
    )
    assert settings.http_host == "0.0.0.0"  # noqa: S104 - a value under test


# --- the allowed conversations


def test_an_empty_list_outside_production_stops_vy(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = refused(monkeypatch, **BOT)
    assert lines == ["VY_ALLOWED_CONVERSATIONS: required unless the environment is production"]


def test_a_list_as_production_stops_vy_and_says_why(
    monkeypatch: pytest.MonkeyPatch, decline: Path
) -> None:
    env = staging(decline, VY_ENVIRONMENT="production")
    (line,) = refused(monkeypatch, **env)
    assert line.startswith(
        "VY_ALLOWED_CONVERSATIONS: must be empty when VY_ENVIRONMENT is production"
    )
    assert "environment changed, not its list emptied" in line


def test_production_with_no_list_starts(monkeypatch: pytest.MonkeyPatch, decline: Path) -> None:
    env = staging(decline, VY_ENVIRONMENT="production")
    del env["VY_ALLOWED_CONVERSATIONS"]
    assert load(monkeypatch, **env).production


def test_the_list_is_comma_separated(monkeypatch: pytest.MonkeyPatch) -> None:
    other = "19:fedcba9876543210fedcba9876543210@thread.v2"
    settings = load(monkeypatch, VY_ALLOWED_CONVERSATIONS=f" {CHAT} ,{other},", **BOT)
    assert settings.allowed_conversations == (CHAT, other)


@pytest.mark.parametrize("entry", ["19:*@thread.v2", "19:abc?@thread.v2", "19:a b@thread.v2"])
def test_a_wildcard_in_the_list_stops_vy(monkeypatch: pytest.MonkeyPatch, entry: str) -> None:
    lines = refused(monkeypatch, VY_ALLOWED_CONVERSATIONS=entry, **BOT)
    assert lines == ["VY_ALLOWED_CONVERSATIONS: must be whole conversation IDs, with no wildcard"]


# --- listening, guards and limits


def test_the_two_ports_must_differ(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = refused(monkeypatch, VY_HEALTH_PORT="3978")
    assert lines == ["VY_HEALTH_PORT: must differ from VY_HTTP_PORT"]


@pytest.mark.parametrize("value", ["0", "70000", "http"])
def test_a_port_that_is_not_one_stops_vy(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    assert refused(monkeypatch, VY_HTTP_PORT=value) == ["VY_HTTP_PORT: must be a port, 1 to 65535"]


@pytest.mark.parametrize("hosts", ["*.trafficmanager.net", "SMBA.trafficmanager.net", "a b", ","])
def test_reply_hosts_are_exact_names(monkeypatch: pytest.MonkeyPatch, hosts: str) -> None:
    lines = refused(monkeypatch, VY_REPLY_HOSTS=hosts)
    assert lines == ["VY_REPLY_HOSTS: must be exact host names, in lower case, and not empty"]


def test_the_decline_file_is_required_outside_development(
    monkeypatch: pytest.MonkeyPatch, decline: Path
) -> None:
    env = staging(decline)
    del env["VY_DECLINE_FILE"]
    lines = refused(monkeypatch, **env)
    assert lines == ["VY_DECLINE_FILE: required unless the environment is development"]


@pytest.mark.parametrize("value", ["0", "61"])
def test_the_decline_poll_is_one_to_sixty_seconds(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    lines = refused(monkeypatch, VY_DECLINE_POLL_SECONDS=value)
    assert lines == ["VY_DECLINE_POLL_SECONDS: must be 1 to 60 seconds"]


# --- shared state


@pytest.mark.parametrize(("ttl", "window"), [("59", "5"), ("60", "7"), ("600", "61")])
def test_a_claim_outlives_the_update_window_tenfold(
    monkeypatch: pytest.MonkeyPatch, ttl: str, window: str
) -> None:
    lines = refused(monkeypatch, VY_DEDUP_TTL_SECONDS=ttl, VY_UPDATE_WINDOW_SECONDS=window)
    assert lines == [
        "VY_DEDUP_TTL_SECONDS: must be at least 60, and at least ten times VY_UPDATE_WINDOW_SECONDS"
    ]


def test_the_store_is_required_outside_development(
    monkeypatch: pytest.MonkeyPatch, decline: Path
) -> None:
    env = staging(decline)
    del env["VY_STATE_URL"]
    lines = refused(monkeypatch, **env)
    assert lines == ["VY_STATE_URL: required unless the environment is development"]


def test_development_may_run_with_no_store(monkeypatch: pytest.MonkeyPatch) -> None:
    assert load(monkeypatch).state_url.get_secret_value() == ""


@pytest.mark.parametrize(
    ("url", "rule"),
    [
        ("redis://vy:pw@redis.example.test:6379", "must use rediss:// except to a loopback host"),
        ("rediss://redis.example.test:6380", "must carry credentials except to a loopback host"),
        ("http://redis.example.test", "must be a Redis URL"),
        ("rediss://", "must be a Redis URL"),
        ("rediss://vy:pw@redis.example.test:port", "must be a Redis URL"),
    ],
)
def test_the_stores_address_has_rules(monkeypatch: pytest.MonkeyPatch, url: str, rule: str) -> None:
    assert refused(monkeypatch, VY_STATE_URL=url) == [f"VY_STATE_URL: {rule}"]


@pytest.mark.parametrize(
    "url",
    [
        STORE + "?ssl_cert_reqs=none",
        STORE + "?ssl_check_hostname=false",
        STORE + "?",
        STORE + "#fragment",
        "redis://127.0.0.1:6379?ssl_cert_reqs=none",
    ],
)
def test_the_stores_address_takes_no_query_string(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    lines = refused(monkeypatch, VY_STATE_URL=url)
    assert lines == ["VY_STATE_URL: must carry no query string or fragment"]


@pytest.mark.parametrize("url", ["redis://127.0.0.1:6379", "redis://localhost:6379/1", STORE])
def test_a_store_on_loopback_needs_neither_tls_nor_credentials(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    assert load(monkeypatch, VY_STATE_URL=url).state_url.get_secret_value() == url


@pytest.mark.parametrize("url", ["redis://127.0.0.1:6379/cache", "redis://127.0.0.1/0/1"])
def test_the_stores_address_ends_with_no_path_or_a_databases_number(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    # The client's database is a number. Any other path would pass here and fail where the
    # client is built, with no setting named.
    lines = refused(monkeypatch, VY_STATE_URL=url)
    assert lines == ["VY_STATE_URL: must end with no path, or with a database's number"]


@pytest.mark.parametrize("url", ["redis://127.0.0.1:6379", "redis://127.0.0.1/", "redis://[::1]/3"])
def test_the_stores_address_may_name_a_database(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    assert load(monkeypatch, VY_STATE_URL=url).state_url.get_secret_value() == url


# --- the bot's two IDs


@pytest.mark.parametrize(
    "tenant", ["contoso.example", "common", "2222-2222", "{22222222-2222-2222-2222-222222222222}"]
)
def test_the_tenant_is_its_id_and_not_its_domain_name(
    monkeypatch: pytest.MonkeyPatch, tenant: str
) -> None:
    # The sign-in service takes a domain name, so Vy would sign in, and then refuse every
    # activity, whose tenant is an ID.
    lines = refused(
        monkeypatch, **{**BOT, "VY_ALLOWED_CONVERSATIONS": CHAT, "VY_TENANT_ID": tenant}
    )
    assert lines == ["VY_TENANT_ID: must be the tenant's ID, a GUID, and not its domain name"]


def test_the_application_is_its_id(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = refused(
        monkeypatch, **{**BOT, "VY_ALLOWED_CONVERSATIONS": CHAT, "VY_CLIENT_ID": "vy-dev-bot"}
    )
    assert lines == ["VY_CLIENT_ID: must be the application's ID, a GUID"]


def test_the_two_ids_are_read_in_lower_case(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load(
        monkeypatch,
        **{
            **BOT,
            "VY_ALLOWED_CONVERSATIONS": CHAT,
            "VY_CLIENT_ID": " AAAAAAAA-1111-1111-1111-11111111AAAA ",
            "VY_TENANT_ID": "BBBBBBBB-2222-2222-2222-22222222BBBB",
        },
    )
    assert settings.client_id == "aaaaaaaa-1111-1111-1111-11111111aaaa"
    assert settings.tenant_id == "bbbbbbbb-2222-2222-2222-22222222bbbb"


def test_the_stores_authority_must_be_a_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    lines = refused(monkeypatch, VY_STATE_CA_FILE=str(tmp_path / "missing.pem"))
    assert lines == ["VY_STATE_CA_FILE: must name a file that exists"]


# --- the socket path


def test_the_grace_period_defaults_by_delivery_path(monkeypatch: pytest.MonkeyPatch) -> None:
    http = load(monkeypatch, VY_ALLOWED_CONVERSATIONS=CHAT, **BOT)
    assert http.grace_seconds == 30
    socket = load(monkeypatch, VY_DELIVERY="socket")
    assert socket.socket_stop_seconds == 60
    assert socket.grace_seconds == 65


def test_the_grace_period_is_required_in_socket_mode_outside_development(
    monkeypatch: pytest.MonkeyPatch, decline: Path
) -> None:
    (line,) = refused(monkeypatch, **staging(decline, VY_DELIVERY="socket"))
    assert line.startswith("VY_STOP_GRACE_SECONDS: required in socket mode")
    settings = load(monkeypatch, VY_STOP_GRACE_SECONDS="65")
    assert settings.grace_seconds == 65


def test_a_grace_period_shorter_than_the_waits_stops_vy(
    monkeypatch: pytest.MonkeyPatch, decline: Path
) -> None:
    env = staging(decline, VY_DELIVERY="socket", VY_STOP_GRACE_SECONDS="30")
    lines = refused(monkeypatch, **env)
    assert lines == ["VY_STOP_GRACE_SECONDS: must cover the socket path's waits and its margin"]


def test_a_holders_record_lasts_four_heartbeats(
    monkeypatch: pytest.MonkeyPatch, decline: Path
) -> None:
    env = staging(
        decline, VY_DELIVERY="socket", VY_STOP_GRACE_SECONDS="65", VY_SOCKET_RECORD_SECONDS="19"
    )
    lines = refused(monkeypatch, **env)
    assert lines == ["VY_SOCKET_RECORD_SECONDS: must be at least four heartbeats, 20 seconds"]


@pytest.mark.parametrize("regions", ["mars", "amer,mars"])
def test_required_regions_are_regions_teams_offers(
    monkeypatch: pytest.MonkeyPatch, decline: Path, regions: str
) -> None:
    env = staging(
        decline,
        VY_DELIVERY="socket",
        VY_STOP_GRACE_SECONDS="65",
        VY_SOCKET_REGIONS_REQUIRED=regions,
    )
    lines = refused(monkeypatch, **env)
    assert lines == ["VY_SOCKET_REGIONS_REQUIRED: must be regions Teams offers, and not empty"]


def test_the_socket_settings_are_not_checked_on_the_https_path(
    monkeypatch: pytest.MonkeyPatch, decline: Path
) -> None:
    settings = load(monkeypatch, **staging(decline, VY_SOCKET_RECORD_SECONDS="1"))
    assert settings.delivery == "http"


# --- an error names the setting and never a value


def test_every_broken_setting_has_its_own_line(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = refused(monkeypatch, VY_ENVIRONMENT="prod", VY_DELIVERY="relay", VY_HTTP_PORT="x")
    assert lines == [
        "VY_DELIVERY: must be http or socket",
        "VY_ENVIRONMENT: must be development, staging or production",
        "VY_HTTP_PORT: must be a port, 1 to 65535",
    ]


def test_no_error_shows_a_value(monkeypatch: pytest.MonkeyPatch) -> None:
    marker = "marker-7f3a"
    with pytest.raises(SettingsError) as caught:
        load(
            monkeypatch,
            VY_ENVIRONMENT=marker,
            VY_CLIENT_SECRET=f"secret-{marker}",
            VY_STATE_URL=f"rediss://vy:{marker}@redis.example.test?ssl_cert_reqs=none",
            VY_ALLOWED_CONVERSATIONS=f"19:{marker}*",
            VY_REPLY_HOSTS=f"{marker}.example.test/path",
            VY_HTTP_PORT=marker,
        )
    assert marker not in str(caught.value)
    assert marker not in repr(caught.value)
    assert all(line.startswith("VY_") for line in caught.value.lines)


def test_a_secret_is_not_in_the_settings_text(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load(monkeypatch, VY_ALLOWED_CONVERSATIONS=CHAT, VY_STATE_URL=STORE, **BOT)
    assert SECRET not in repr(settings)
    assert "made-up-password" not in repr(settings)


# --- the two helpers


@pytest.mark.parametrize("host", ["127.0.0.1", "127.8.9.1", "::1", "[::1]", "localhost"])
def test_loopback_hosts(host: str) -> None:
    assert is_loopback(host)


@pytest.mark.parametrize("host", ["0.0.0.0", "10.0.0.1", "example.test", ""])  # noqa: S104 - values under test
def test_hosts_that_are_not_loopback(host: str) -> None:
    assert not is_loopback(host)


@pytest.mark.parametrize("host", ["smba.trafficmanager.net", "graph.microsoft.com", "a-b.c"])
def test_host_names(host: str) -> None:
    assert is_host_name(host)


@pytest.mark.parametrize("host", ["", "A.b", "a_b.c", "-a.b", "a..b", "a.b/", "a" * 254, "*.a.b"])
def test_what_is_not_a_host_name(host: str) -> None:
    assert not is_host_name(host)


# --- .env.example lists every setting with its default


def test_the_example_file_lists_every_setting_with_its_default() -> None:
    example = Path(__file__).parent.parent / ".env.example"
    listed = {
        line.partition("=")[0]
        for line in example.read_text().splitlines()
        if line.startswith("VY_")
    }
    ours = {"VY_" + name.upper() for name in Settings.model_fields}
    assert ours <= listed
    assert listed - ours == {
        "VY_LLM_PROVIDER",
        "VY_LLM_BASE_URL",
        "VY_MODEL",
        "VY_OPENAI_API",
        "VY_LLM_API_KEY",
    }
    from_example = load_settings(env_file=str(example))
    assert from_example == load_settings(env_file=None)
    assert from_example.local_mode


# --- the two agents: the profile, and the investigator's users (FR-072, FR-073)

ANALYST = "aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa"
OTHER_ANALYST = "bbbbbbbb-2222-4222-8222-bbbbbbbbbbbb"
WHERE_FROM = (
    "such a name can come from the deployment's settings, the settings file, "
    "or a Service of the pod's namespace"
)


def investigator(**more: str) -> dict[str, str]:
    """An investigator's settings, with credentials, that are valid as they stand."""
    return {
        **BOT,
        "VY_PROFILE": "investigator",
        "VY_ALLOWED_CONVERSATIONS": CHAT,
        "VY_AGENT_ALLOWED_USERS": ANALYST,
        **more,
    }


def test_the_profile_is_the_assistant_unless_set(monkeypatch: pytest.MonkeyPatch) -> None:
    assert load(monkeypatch).profile == "assistant"
    assert load(monkeypatch, VY_PROFILE="investigator").profile == "investigator"


@pytest.mark.parametrize("profile", ["Investigator", "agent", "assistant,investigator"])
def test_a_profile_vy_does_not_know_stops_it(monkeypatch: pytest.MonkeyPatch, profile: str) -> None:
    lines = refused(monkeypatch, VY_PROFILE=profile)
    assert lines == ["VY_PROFILE: must be assistant or investigator"]


def test_the_investigators_users_are_read_in_lower_case(monkeypatch: pytest.MonkeyPatch) -> None:
    users = f" {ANALYST.upper()} , {OTHER_ANALYST}, "
    settings = load(monkeypatch, **investigator(VY_AGENT_ALLOWED_USERS=users))
    assert settings.agent_allowed_users == (ANALYST, OTHER_ANALYST)


def test_an_investigator_with_credentials_needs_its_list(monkeypatch: pytest.MonkeyPatch) -> None:
    env = investigator()
    del env["VY_AGENT_ALLOWED_USERS"]
    (line,) = refused(monkeypatch, **env)
    assert line.startswith("VY_AGENT_ALLOWED_USERS: required for the investigator")


@pytest.mark.parametrize(
    "entry",
    [
        "29:1abcDEF-user_id-with:colon",
        "someone@example.test",
        "aaaaaaaa-1111-4111-8111-aaaaaaaaaaa",
        "00000000-0000-0000-0000-0000000000020",
    ],
)
def test_the_list_holds_directory_object_ids_and_nothing_else(
    monkeypatch: pytest.MonkeyPatch, entry: str
) -> None:
    # The ID Teams gives a bot for a person differs from bot to bot, and nobody knows it before
    # that person's first message. Its form alone refuses it.
    users = f"{ANALYST},{entry}"
    (line,) = refused(monkeypatch, **investigator(VY_AGENT_ALLOWED_USERS=users))
    assert line.startswith("VY_AGENT_ALLOWED_USERS: must be directory object IDs")
    assert entry not in line


def test_the_list_is_ignored_in_the_local_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load(monkeypatch, VY_PROFILE="investigator")
    assert settings.local_mode
    assert settings.agent_allowed_users == ()
    with_one = load(monkeypatch, VY_PROFILE="investigator", VY_AGENT_ALLOWED_USERS="not-an-id")
    assert with_one.local_mode


@pytest.mark.parametrize(
    "name",
    [
        "VY_AGENT_ALLOWED_USERS",
        "VY_ASSISTANT_APP_ID",
        "VY_CASE_MCP_URL",
        "VY_CASE_CLIENT_SECRET",
        "vy_case_token_url",
        "Vy_Agent_Allowed_Users",
    ],
)
def test_the_assistant_refuses_a_setting_that_is_the_investigators(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    marker = "made-up-value-7c3e"
    (line,) = refused(monkeypatch, **{name: marker})
    assert line == f"{name}: belongs to the investigator and stops the assistant; {WHERE_FROM}"
    assert marker not in line


def test_the_investigator_refuses_the_setting_that_is_the_assistants(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (line,) = refused(monkeypatch, **investigator(VY_INVESTIGATOR_APP_ID=BOT["VY_CLIENT_ID"]))
    assert line.startswith("VY_INVESTIGATOR_APP_ID: belongs to the assistant")
    monkeypatch.delenv("VY_INVESTIGATOR_APP_ID")
    # Its own settings are its own: the case system's, and the application ID of the assistant.
    ok = investigator(VY_CASE_MCP_URL="https://cases.example.test", VY_ASSISTANT_APP_ID="none")
    assert load(monkeypatch, **ok).profile == "investigator"


def test_a_refused_name_is_found_in_the_settings_file_too(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("VY_CASE_MCP_URL=https://cases.example.test\nvy_assistant_app_id=none\n")
    with pytest.raises(SettingsError) as caught:
        load_settings(env_file=str(env_file))
    assert [line.partition(":")[0] for line in caught.value.lines] == [
        "VY_CASE_MCP_URL",
        "vy_assistant_app_id",
    ]


@pytest.mark.parametrize("value", ["", "   ", "\t"])
def test_a_setting_left_empty_or_blank_is_not_set(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, value: str
) -> None:
    # `.env.example` lists every setting, the investigator's with nothing after it.
    env_file = tmp_path / ".env"
    env_file.write_text(f"VY_AGENT_ALLOWED_USERS={value}\nVY_CASE_MCP_URL={value}\n")
    monkeypatch.setenv("VY_ASSISTANT_APP_ID", value)
    assert load_settings(env_file=str(env_file)).profile == "assistant"


def test_a_name_left_empty_in_the_environment_does_not_hide_it_in_the_settings_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # The settings class drops an empty variable and reads the file. The refusal must read the
    # pair the same way, or the assistant starts with a case setting in its file.
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"VY_CASE_MCP_URL=https://cases.example.test\nVY_AGENT_ALLOWED_USERS={ANALYST}\n"
    )
    monkeypatch.setenv("VY_CASE_MCP_URL", "")
    monkeypatch.setenv("VY_AGENT_ALLOWED_USERS", "   ")
    with pytest.raises(SettingsError) as caught:
        load_settings(env_file=str(env_file))
    assert [line.partition(":")[0] for line in caught.value.lines] == [
        "VY_AGENT_ALLOWED_USERS",
        "VY_CASE_MCP_URL",
    ]


def test_one_start_shows_a_wrong_value_and_the_other_profiles_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A namespace with a Service named `vy-http` and one named `vy-case-mcp` sets both.
    lines = refused(
        monkeypatch,
        VY_HTTP_PORT="tcp://10.0.0.7:3978",
        VY_CASE_MCP_SERVICE_HOST="10.0.0.9",
    )
    assert [line.partition(":")[0] for line in lines] == [
        "VY_HTTP_PORT",
        "VY_CASE_MCP_SERVICE_HOST",
    ]


def test_when_the_profile_itself_is_refused_no_other_name_is_judged_by_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lines = refused(monkeypatch, VY_PROFILE="a third agent", VY_CASE_MCP_URL="https://x.test")
    assert lines == ["VY_PROFILE: must be assistant or investigator"]
    # Told in lower case in the settings file's own way, the profile is still the one named.
    monkeypatch.setenv("VY_PROFILE", "")
    monkeypatch.setenv("vy_profile", "investigator")
    monkeypatch.setenv("VY_HTTP_PORT", "not-a-port")
    names = [line.partition(":")[0] for line in refused(monkeypatch)]
    assert names == ["VY_HTTP_PORT"]


@pytest.mark.parametrize(
    ("name", "logged"),
    [
        ("VY_CASE_MCP_URL", "VY_CASE_MCP_URL"),
        ("vy_case_token_url", "VY_CASE_TOKEN_URL"),
        ("VY_PROFILE", "VY_PROFILE"),
        # A name a Service made can be longer than a setting's, or hold what a setting's can't.
        ("VY_CASE_" + "X" * 70, "VY_CASE_"),
        ("vy_case_mcp.port", "VY_CASE_"),
        ("VY_HTTP-PORT", None),
        ("?", None),
    ],
)
def test_a_names_form_in_the_log(name: str, logged: str | None) -> None:
    assert log_name(name) == logged


def test_a_pod_is_known_by_kubernetes_own_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("KUBERNETES_SERVICE_HOST", raising=False)
    assert not in_cluster()
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.0.0.1")
    assert in_cluster()
