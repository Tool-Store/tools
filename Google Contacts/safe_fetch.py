"""Download user-supplied links: public https hosts only, limited redirects and size."""

import ipaddress
import socket
from urllib.parse import urljoin, urlparse

import requests

MAX_REDIRECTS = 3
_CHUNK_BYTES = 64 * 1024


def fetch_public_url(url: str, *, max_bytes: int, timeout: int = 30) -> bytes:
    """Download a public https URL and return its bytes.

    Every hop of a redirect is checked again, so a public link cannot bounce to an internal address.
    """
    for _ in range(MAX_REDIRECTS + 1):
        host = _require_public_https(url)
        with requests.get(url, timeout=timeout, stream=True, allow_redirects=False) as resp:
            if resp.is_redirect:
                url = urljoin(url, resp.headers.get("Location", ""))
                continue
            if not resp.ok:
                raise RuntimeError(f"Download from {host} failed with HTTP {resp.status_code}.")
            return _read_capped(resp, max_bytes)
    raise RuntimeError(f"Download stopped after {MAX_REDIRECTS} redirects.")


def _require_public_https(url: str) -> str:
    """Return the URL's host, or raise if it is not https or resolves to a non-public address."""
    parsed = urlparse(url)
    host = parsed.hostname
    if parsed.scheme != "https" or not host:
        raise ValueError("Only public https:// links are allowed.")
    try:
        addresses = socket.getaddrinfo(host, parsed.port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise ValueError(f"Could not resolve host '{host}'.") from exc
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0].split("%", 1)[0])
        if not ip.is_global:
            raise ValueError(f"Links to private or internal addresses are not allowed ('{host}').")
    return host


def _read_capped(resp: requests.Response, max_bytes: int) -> bytes:
    chunks = []
    size = 0
    for chunk in resp.iter_content(chunk_size=_CHUNK_BYTES):
        size += len(chunk)
        if size > max_bytes:
            raise ValueError(f"File is larger than the {max_bytes // (1024 * 1024)} MB limit.")
        chunks.append(chunk)
    return b"".join(chunks)
