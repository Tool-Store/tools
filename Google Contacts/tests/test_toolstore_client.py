import time

import pytest

import toolstore_client
from toolstore_client import ToolStoreClient


class FakeResponse:
    def __init__(self, status_code=200, body=None):
        self.status_code = status_code
        self.ok = 200 <= status_code < 300
        self._body = body or {}
        self.text = str(self._body)

    def json(self):
        return self._body


@pytest.fixture
def client(monkeypatch):
    for name, value in {
        "TOOLSTORE_API_BASE": "https://api.test/dev_api/v1",
        "TOOLSTORE_JWT": "jwt",
        "TOOLSTORE_DEV_SLUG": "dev",
        "TOOLSTORE_TOOL_SLUG": "google-contacts",
        "TOOLSTORE_USER_ID": "u1",
        "TOOLSTORE_USER_SLUG": "user",
        "TOOLSTORE_OAUTH_TOKEN_ENDPOINT": "https://api.test/refresh",
    }.items():
        monkeypatch.setenv(name, value)
    return ToolStoreClient()


def _user_data(expiry):
    return {"oauth": {"google": {"access_token": "old", "refresh_token": "r1", "expiry": expiry}}}


def test_valid_token_is_returned_without_refresh(client, monkeypatch):
    monkeypatch.setattr(client, "get_user_data", lambda: _user_data(str(time.time() + 3600)))
    monkeypatch.setattr(toolstore_client.requests, "post", lambda *a, **k: pytest.fail("should not refresh"))
    assert client.get_oauth_access_token("google") == "old"


def test_force_refresh_gets_and_saves_a_new_token(client, monkeypatch):
    saved = {}
    monkeypatch.setattr(client, "get_user_data", lambda: _user_data(str(time.time() + 3600)))
    monkeypatch.setattr(client, "update_user_data", lambda doc: saved.update(doc))
    monkeypatch.setattr(
        toolstore_client.requests,
        "post",
        lambda url, json, headers, timeout: FakeResponse(200, {"access_token": "new", "expires_in": 3600}),
    )
    assert client.get_oauth_access_token("google", force_refresh=True) == "new"
    assert saved["oauth"]["google"]["access_token"] == "new"
    assert saved["oauth"]["google"]["refresh_token"] == "r1"


def test_expired_token_without_refresh_path_asks_to_reconnect(client, monkeypatch):
    monkeypatch.setattr(client, "get_user_data", lambda: {"oauth": {"google": {"access_token": "old", "expiry": "1"}}})
    with pytest.raises(RuntimeError, match="re-connect"):
        client.get_oauth_access_token("google")


def test_upload_reads_storage_path_from_file_path_field(client, monkeypatch):
    monkeypatch.setattr(
        toolstore_client.requests,
        "post",
        lambda *a, **k: FakeResponse(200, {"upload_url": "https://upload", "file_path": "dev/tool/user/a.csv"}),
    )
    monkeypatch.setattr(toolstore_client.requests, "put", lambda *a, **k: FakeResponse(200))
    assert client.upload_file("a.csv", b"x")["storage_path"] == "dev/tool/user/a.csv"


def test_download_url_encodes_file_name(client, monkeypatch):
    requested = {}

    def fake_get(url, headers, timeout):
        requested["url"] = url
        return FakeResponse(200, {"download_url": "https://download"})

    monkeypatch.setattr(toolstore_client.requests, "get", fake_get)
    assert client.get_download_url("my contacts.vcf") == "https://download"
    assert requested["url"].endswith("/user/my%20contacts.vcf")
