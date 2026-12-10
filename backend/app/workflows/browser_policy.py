"""Exact-host request checks for the typed browser adapter.

This is a policy check, not a complete network sandbox: browser DNS resolution
must later be bound to the checked address before enabling live execution.
"""

import ipaddress
import socket
from collections.abc import Callable, Iterable
from urllib.parse import urlsplit

from app.workflows.fixture_constants import LOCAL_TASK_BOARD_DOMAIN


def resolve_addresses(hostname: str) -> list[str]:
    return sorted({item[4][0] for item in socket.getaddrinfo(hostname, 443,
                                                              type=socket.SOCK_STREAM)})


def validate_browser_request(url: str, allowed_domain: str,
                             resolver: Callable[[str], Iterable[str]] = resolve_addresses,
                             *, allow_local_fixture: bool = False) -> None:
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Browser URL is malformed") from exc
    if (parsed.scheme != "https" or parsed.hostname != allowed_domain or
            parsed.username or parsed.password or port not in {None, 443}):
        raise ValueError("Browser request is outside exact HTTPS domain scope")
    if allowed_domain == LOCAL_TASK_BOARD_DOMAIN:
        if not allow_local_fixture:
            raise ValueError("Local browser fixture is available only to its offline adapter")
        return
    if allowed_domain.endswith(".invalid"):
        raise ValueError("Reserved browser domains are not allowed")
    if parsed.hostname is None or not allowed_domain or allowed_domain.endswith(".local"):
        raise ValueError("Browser request has an invalid domain")
    try:
        ipaddress.ip_address(allowed_domain)
    except ValueError:
        pass
    else:
        raise ValueError("Browser request cannot target an IP literal")
    try:
        addresses = list(resolver(allowed_domain))
    except OSError as exc:
        raise ValueError("Browser domain could not be resolved") from exc
    if not addresses:
        raise ValueError("Browser domain could not be resolved")
    try:
        if not all(ipaddress.ip_address(address).is_global for address in addresses):
            raise ValueError("Browser domain must resolve only to public addresses")
    except ValueError as exc:
        if "public addresses" in str(exc):
            raise
        raise ValueError("Browser domain resolved to an invalid address") from exc
