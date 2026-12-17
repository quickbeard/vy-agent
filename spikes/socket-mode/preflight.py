"""Checks, before any credential is sent, that the network lets us reach Teams' socket hosts."""

import asyncio
import socket
import ssl
from urllib.parse import urlsplit

import httpx2

REGIONS = ("amer", "emea", "apac")
# Who signs the certificates Microsoft's hosts present. Another issuer means that something on the
# network opens the connection and can read what passes, tokens included.
KNOWN_ISSUERS = ("Microsoft Corporation", "DigiCert Inc")


def _issuer(host: str) -> str:
    context = ssl.create_default_context()
    with (
        socket.create_connection((host, 443), timeout=15) as raw,
        context.wrap_socket(raw, server_hostname=host) as tls,
    ):
        certificate = tls.getpeercert() or {}
    fields = {key: value for part in certificate.get("issuer", ()) for key, value in part}
    return str(fields.get("organizationName", "unknown"))


async def check(region: str) -> tuple[bool, str]:
    host = f"{region}.botapi.skype.com"
    try:
        async with httpx2.AsyncClient(timeout=20, follow_redirects=False) as client:
            answer = await client.post(f"https://{host}/v3/websockets/connect")  # no credentials
        issuer = await asyncio.to_thread(_issuer, host)
    except (httpx2.HTTPError, OSError) as error:
        return False, f"{host}: {type(error).__name__}: {error}"
    if answer.is_redirect:
        return (
            False,
            f"{host}: blocked, redirected to {urlsplit(answer.headers.get('location', '')).hostname}",
        )
    if issuer not in KNOWN_ISSUERS:
        return False, f"{host}: reachable, but its traffic is inspected (certificate from {issuer})"
    return True, f"{host}: reachable (HTTP {answer.status_code} without credentials, as expected)"


async def network_ok() -> bool:
    results = await asyncio.gather(*(check(region) for region in REGIONS))
    for passed, detail in results:
        print(f"{'ok  ' if passed else 'FAIL'}  {detail}")
    return all(passed for passed, _ in results)
