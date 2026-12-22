import socket

import pytest

import safe_fetch
from safe_fetch import fetch_public_url


class FakeResponse:
    def __init__(self, status_code=200, chunks=(b"data",), location=None):
        self.status_code = status_code
        self.ok = 200 <= status_code < 300
        self.is_redirect = location is not None
        self.headers = {"Location": location} if location else {}
        self._chunks = chunks

    def iter_content(self, chunk_size):
        return iter(self._chunks)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def resolve(monkeypatch):
    """Map host names to IPs instead of using real DNS."""
    addresses = {"public.example": "93.184.216.34", "internal.example": "10.0.0.5", "meta.example": "169.254.169.254"}

    def fake_getaddrinfo(host, port, proto=0):
        if host not in addresses:
            raise socket.gaierror("unknown host")
        return [(socket.AF_INET, socket.SOCK_STREAM, proto, "", (addresses[host], port))]

    monkeypatch.setattr(safe_fetch.socket, "getaddrinfo", fake_getaddrinfo)


def _serve(monkeypatch, *responses):
    queue = list(responses)
    monkeypatch.setattr(safe_fetch.requests, "get", lambda url, **kwargs: queue.pop(0))


def test_public_https_link_is_downloaded(resolve, monkeypatch):
    _serve(monkeypatch, FakeResponse(chunks=(b"BEGIN:", b"VCARD")))
    assert fetch_public_url("https://public.example/a.vcf", max_bytes=100) == b"BEGIN:VCARD"


@pytest.mark.parametrize(
    "url",
    ["http://public.example/a.vcf", "ftp://public.example/a.vcf", "https://internal.example/a", "https://meta.example/"],
)
def test_non_https_and_internal_links_are_refused(resolve, url):
    with pytest.raises(ValueError):
        fetch_public_url(url, max_bytes=100)


def test_redirect_to_internal_address_is_refused(resolve, monkeypatch):
    _serve(monkeypatch, FakeResponse(302, location="https://internal.example/secret"))
    with pytest.raises(ValueError, match="private or internal"):
        fetch_public_url("https://public.example/a.vcf", max_bytes=100)


def test_files_over_the_size_limit_are_refused(resolve, monkeypatch):
    _serve(monkeypatch, FakeResponse(chunks=(b"x" * 60, b"x" * 60)))
    with pytest.raises(ValueError, match="larger than"):
        fetch_public_url("https://public.example/a.vcf", max_bytes=100)


def test_http_errors_are_reported_without_the_full_link(resolve, monkeypatch):
    _serve(monkeypatch, FakeResponse(403))
    with pytest.raises(RuntimeError, match="public.example failed with HTTP 403"):
        fetch_public_url("https://public.example/a.vcf?X-Goog-Signature=secret", max_bytes=100)


def test_unknown_host_is_reported(resolve):
    with pytest.raises(ValueError, match="Could not resolve"):
        fetch_public_url("https://nowhere.example/a.vcf", max_bytes=100)
