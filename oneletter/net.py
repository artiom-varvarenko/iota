"""Local network helpers: the pairing token, the laptop's LAN address and the QR code for the phone.

Nothing here sends a packet off the machine: the LAN address comes from the routing table (a UDP socket
that is connected but never written to), not from asking an outside server.
"""

from __future__ import annotations

import hmac
import io
import ipaddress
import logging
import secrets
import socket
from collections.abc import Iterable
from urllib.parse import urlsplit

import segno

log = logging.getLogger(__name__)

COOKIE = "oneletter_pair"
PAIR_PARAM = "t"  # the query parameter that carries the pairing token

# Connecting a UDP socket to these picks the outgoing interface without sending anything.
_PROBES = ("10.255.255.255", "192.168.255.255", "172.31.255.255")


def new_token() -> str:
    return secrets.token_urlsafe(16)


def token_ok(given: object, token: str) -> bool:
    """Constant-time comparison; anything that is not a non-empty string is wrong."""
    if not isinstance(given, str) or not given or not token:
        return False
    return hmac.compare_digest(given.encode("utf-8", "replace"), token.encode("utf-8"))


def is_loopback(address: str | None) -> bool:
    if not address:
        return False
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_loopback


def _usable(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return not (ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast)


def _from_route(probe: str) -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((probe, 9))
            address = s.getsockname()[0]
    except OSError:
        return None
    return address if _usable(address) else None


def _from_hostname() -> list[str]:
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
    except OSError:
        return []
    return [str(info[4][0]) for info in infos if _usable(str(info[4][0]))]


def lan_address() -> str | None:
    """The laptop's IPv4 address on the local network, or None when it has none."""
    for probe in _PROBES:
        address = _from_route(probe)
        if address:
            return address
    found = _from_hostname()
    private = [a for a in found if ipaddress.ip_address(a).is_private]
    return (private or found or [None])[0]


def phone_url(host: str, port: int, token: str | None) -> str:
    shown = f"[{host}]" if ":" in host else host
    url = f"http://{shown}:{port}/"
    return f"{url}?{PAIR_PARAM}={token}" if token else url


def qr_svg(url: str) -> bytes:
    """The URL as a QR code in SVG, white on a dark page so it fits the stage's dark theme."""
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="svg", scale=8, border=2, dark="#000000", light="#ffffff")
    return buf.getvalue()


def all_local(urls: Iterable[str | None]) -> bool:
    """True when every given service URL points at this machine (loopback or 'localhost')."""
    for url in urls:
        if url is None:
            continue
        host = urlsplit(url).hostname
        if host is None:
            return False
        if host != "localhost" and not is_loopback(host):
            return False
    return True
