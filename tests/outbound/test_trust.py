"""The TLS context of Vy's clients, and the check at start (FR-020, R7)."""

import socket
import ssl
from pathlib import Path

import certifi
import pytest

from tests.conftest import CapturedLog
from tests.standins.tls_host import MadeUpAuthority, make_authority, serve_silence, serve_tls
from vy_agent.observability.logging import Events
from vy_agent.outbound.trust import (
    UntrustedCertificateError,
    check_host,
    check_hosts,
    keepalive_options,
    set_keepalive,
    tls_context,
)


@pytest.fixture
def authority(tmp_path: Path) -> MadeUpAuthority:
    return make_authority(tmp_path)


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_the_context_holds_the_bundled_authorities_and_verifies() -> None:
    context = tls_context()
    assert context.verify_mode is ssl.CERT_REQUIRED
    assert context.check_hostname
    bundled = ssl.create_default_context(cafile=certifi.where()).cert_store_stats()
    assert context.cert_store_stats() == bundled
    assert bundled["x509_ca"] > 50
    assert tls_context() is context


def test_the_environments_trust_settings_add_nothing(
    authority: MadeUpAuthority, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = tls_context().cert_store_stats()
    monkeypatch.setenv("SSL_CERT_FILE", str(authority.authority_file))
    monkeypatch.setenv("SSL_CERT_DIR", str(authority.authority_file.parent))
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(authority.authority_file))
    tls_context.cache_clear()
    try:
        assert tls_context().cert_store_stats() == before
    finally:
        tls_context.cache_clear()


async def test_the_stand_in_serves_tls_that_its_own_authority_vouches_for(
    authority: MadeUpAuthority,
) -> None:
    trusting = ssl.create_default_context(cafile=str(authority.authority_file))
    async with serve_tls(authority) as port:
        assert await check_host("localhost", port, context=trusting)


async def test_a_certificate_no_public_authority_issued_fails_by_the_hosts_name(
    authority: MadeUpAuthority,
) -> None:
    async with serve_tls(authority) as port:
        with pytest.raises(UntrustedCertificateError) as caught:
            await check_host("localhost", port)
    assert caught.value.host == "localhost"


async def test_it_fails_even_when_the_environment_names_its_authority(
    authority: MadeUpAuthority, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SSL_CERT_FILE", str(authority.authority_file))
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(authority.authority_file))
    monkeypatch.setenv("CURL_CA_BUNDLE", str(authority.authority_file))
    tls_context.cache_clear()
    try:
        async with serve_tls(authority) as port:
            with pytest.raises(UntrustedCertificateError):
                await check_host("localhost", port)
    finally:
        tls_context.cache_clear()


async def test_a_host_that_refuses_the_connection_is_not_reached() -> None:
    assert await check_host("localhost", _free_port()) is False


async def test_a_host_that_never_answers_is_not_reached_within_the_limit() -> None:
    async with serve_silence() as port:
        assert await check_host("localhost", port, seconds=0.2) is False


async def test_a_name_with_no_address_is_not_reached() -> None:
    assert await check_host("no-such-host.invalid", seconds=2) is False


async def test_the_check_names_every_host_it_could_not_reach(log: CapturedLog) -> None:
    port = _free_port()
    result = await check_hosts(("localhost", "127.0.0.1"), events=Events(), port=port)
    assert result.unreachable == ("127.0.0.1", "localhost")
    assert sorted(str(line["host"]) for line in log.events("host_unreachable")) == [
        "127.0.0.1",
        "localhost",
    ]


async def test_the_check_stops_for_a_certificate_and_names_the_host(
    authority: MadeUpAuthority, log: CapturedLog
) -> None:
    async with serve_tls(authority) as port:
        with pytest.raises(UntrustedCertificateError) as caught:
            await check_hosts(("localhost",), events=Events(), port=port)
    assert caught.value.host == "localhost"
    assert log.events("certificate_failed")[0]["host"] == "localhost"


def test_keepalive_options_can_be_set_on_a_socket() -> None:
    options = keepalive_options()
    assert (socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1) in options
    with socket.socket() as connection:
        set_keepalive(connection)
        assert connection.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE) != 0
