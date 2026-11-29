"""Local network helpers: the pairing token, the laptop's LAN address and the QR code for the phone.

Nothing here sends a packet off the machine: the LAN address comes from the routing table (a UDP socket
that is connected but never written to), not from asking an outside server.
"""

from __future__ import annotations

import contextlib
import hmac
import io
import ipaddress
import logging
import os
import secrets
import socket
import stat
from collections.abc import Iterable, Mapping
from pathlib import Path
from urllib.parse import urlsplit

import segno

log = logging.getLogger(__name__)

COOKIE = "oneletter_pair"
PAIR_PARAM = "t"  # the query parameter that carries the pairing token
# The paired phone keeps its cookie this long, so closing its browser does not undo the pairing either.
COOKIE_MAX_AGE = 30 * 24 * 3600

# Connecting a UDP socket to these picks the outgoing interface without sending anything.
_PROBES = ("10.255.255.255", "192.168.255.255", "172.31.255.255")


def new_token() -> str:
    return secrets.token_urlsafe(16)


# The pairing code is kept between runs, so a restart does not make the phone scan again.
TOKEN_FILE = "pairing-token"  # noqa: S105 - a file name, not a secret
_TOKEN_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")
_MIN_TOKEN = 16  # new_token() makes 22 characters; anything much shorter was not made by it


def state_dir(env: Mapping[str, str] | None = None) -> Path:
    """The user's state folder for this app: $XDG_STATE_HOME/oneletter, else ~/.local/state/oneletter."""
    env = os.environ if env is None else env
    base = env.get("XDG_STATE_HOME") or ""
    root = Path(base) if base and Path(base).is_absolute() else Path.home() / ".local" / "state"
    return root / "oneletter"


def _readable_token(path: Path) -> str | None:
    """The code kept in `path`, or None when there is none, it is malformed or others could read it."""
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode):
            log.warning("pairing code: %s is not a plain file; making a new code", path)
            return None
        if info.st_mode & 0o077:
            log.warning("pairing code: %s could be read by other users; making a new code", path)
            return None
        token = path.read_text(encoding="ascii").strip()
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        log.warning("pairing code: %s not readable (%s); making a new code", path, exc)
        return None
    if len(token) < _MIN_TOKEN or len(token) > 128 or not set(token) <= _TOKEN_CHARS:
        log.warning("pairing code: %s does not hold a valid code; making a new code", path)
        return None
    return token


def _write_token(path: Path, token: str) -> bool:
    """Write the code readable by this user only (folder 0700, file 0600), replacing any old one at once."""
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        folder = path.parent.lstat()
        if folder.st_uid == os.getuid() and stat.S_IMODE(folder.st_mode) != 0o700:
            path.parent.chmod(0o700)  # a folder made earlier by something else: this user only, too
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        try:
            os.fchmod(fd, 0o600)
            os.write(fd, (token + "\n").encode("ascii"))
        finally:
            os.close(fd)
        os.replace(tmp, path)
    except OSError as exc:
        log.warning("pairing code: could not keep it in %s (%s); it lasts for this run only", path, exc)
        with contextlib.suppress(OSError):
            tmp.unlink()
        return False
    return True


def kept_token(path: Path, fresh: bool = False) -> tuple[str, bool]:
    """The pairing code for this run and whether it was reused from `path`.

    Reuses the code kept in `path` unless `fresh` is set or the file is missing, malformed or readable by
    other users; otherwise makes a new code and keeps it there (a failure to write only logs a warning)."""
    if not fresh:
        token = _readable_token(path)
        if token is not None:
            return token, True
    token = new_token()
    _write_token(path, token)
    return token, False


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
