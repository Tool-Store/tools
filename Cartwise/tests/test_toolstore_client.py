import base64
import json

import httpx
import pytest

import toolstore_client
from toolstore_client import ToolStoreClient, UserIdentity, current_identity, user_id_from_jwt

pytestmark = pytest.mark.anyio


def _jwt(claims: dict) -> str:
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"header.{payload}.signature"


def _fake_headers(monkeypatch: pytest.MonkeyPatch, headers: dict[str, str]) -> None:
    monkeypatch.setattr(toolstore_client, "_request_header", lambda name: headers.get(name, ""))


def test_current_identity_falls_back_to_env_outside_a_request() -> None:
    assert current_identity() == UserIdentity(jwt="env-jwt", user_id="env-user")


def test_user_id_comes_from_the_jwt_subject() -> None:
    assert user_id_from_jwt(_jwt({"sub": "user-9"})) == "user-9"
    assert user_id_from_jwt("not-a-jwt") == ""
    assert user_id_from_jwt("a.!!!.c") == ""


def test_host_headers_win_over_env(monkeypatch: pytest.MonkeyPatch) -> None:
    jwt = _jwt({"sub": "user-9"})
    _fake_headers(monkeypatch, {"X-Toolstore-JWT": jwt, "X-Toolstore-User-Id": "user-9"})
    assert current_identity() == UserIdentity(jwt=jwt, user_id="user-9")


def test_user_id_header_must_match_the_jwt(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_headers(monkeypatch, {"X-Toolstore-JWT": _jwt({"sub": "user-9"}), "X-Toolstore-User-Id": "someone-else"})
    with pytest.raises(PermissionError, match="does not match"):
        current_identity()


def test_current_identity_fails_fast_without_jwt(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TOOLSTORE_JWT")
    with pytest.raises(RuntimeError, match="TOOLSTORE_JWT"):
        current_identity()


async def test_get_user_data_is_empty_for_a_new_user(http, fake_toolstore, identity) -> None:
    assert await ToolStoreClient(identity, http).get_user_data() == {}


async def test_first_save_creates_the_document_then_updates_it(http, fake_toolstore, identity) -> None:
    client = ToolStoreClient(identity, http)
    await client.save_user_data({"a": 1})
    await client.save_user_data({"a": 2})
    assert fake_toolstore.calls == ["PUT", "POST", "PUT"]
    assert await client.get_user_data() == {"a": 2}


async def test_api_errors_raise_with_the_status_code(http, fake_toolstore, identity) -> None:
    fake_toolstore.status_override = 500
    with pytest.raises(RuntimeError, match="HTTP 500"):
        await ToolStoreClient(identity, http).get_user_data()


@pytest.mark.parametrize("status", [401, 403])
async def test_expired_sign_in_says_to_sign_in_again(http, fake_toolstore, identity, status) -> None:
    fake_toolstore.status_override = status
    with pytest.raises(PermissionError, match="Sign in to Tool Store again"):
        await ToolStoreClient(identity, http).get_user_data()


async def test_requests_carry_the_user_jwt(identity) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["Authorization"])
        return httpx.Response(200, json={"data": {}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        await ToolStoreClient(identity, http).get_user_data()
    assert seen == ["Bearer jwt-1"]
