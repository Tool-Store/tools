import base64
import json

import pytest
from conftest import NOW, STORAGE_HOST, FakeStorage

import toolstore_client
from constants import MAX_INPUT_BYTES
from toolstore_client import StorageClient, current_identity, user_id_from_jwt

pytestmark = pytest.mark.anyio


def _jwt(claims: dict) -> str:
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"header.{payload}.signature"


def test_user_id_read_from_jwt() -> None:
    assert user_id_from_jwt(_jwt({"sub": "user-9"})) == "user-9"
    assert user_id_from_jwt("not-a-jwt") == ""


def test_identity_falls_back_to_env_outside_requests() -> None:
    identity = current_identity()

    assert (identity.jwt, identity.user_id) == ("env-jwt", "env-user")


def test_identity_refuses_header_for_another_user(monkeypatch: pytest.MonkeyPatch) -> None:
    headers = {"X-Toolstore-JWT": _jwt({"sub": "user-1"}), "X-Toolstore-User-Id": "user-2"}
    monkeypatch.setattr(toolstore_client, "_request_header", lambda name: headers.get(name, ""))

    with pytest.raises(PermissionError, match="does not match"):
        current_identity()


async def test_list_files(storage: StorageClient, fake_storage: FakeStorage) -> None:
    fake_storage.add("uploads/me.jpg", b"abc", age_hours=2)

    files = await storage.list_files()

    assert [(f.name, f.size_bytes, f.content_type) for f in files] == [("uploads/me.jpg", 3, "image/jpeg")]
    assert files[0].created_at == NOW.replace(hour=10)


async def test_download_returns_bytes(storage: StorageClient, fake_storage: FakeStorage) -> None:
    fake_storage.add("uploads/me.jpg", b"photo-bytes")

    assert await storage.download("uploads/me.jpg") == b"photo-bytes"


async def test_download_refuses_oversized_file_before_fetching(storage: StorageClient, fake_storage: FakeStorage) -> None:
    fake_storage.add("uploads/huge.jpg", b"x" * (MAX_INPUT_BYTES + 1))

    with pytest.raises(ValueError, match="15 MB"):
        await storage.download("uploads/huge.jpg")

    assert all(r.url.host != STORAGE_HOST for r in fake_storage.requests)


async def test_download_missing_file(storage: StorageClient) -> None:
    with pytest.raises(FileNotFoundError, match="list_my_files"):
        await storage.download("uploads/none.jpg")


async def test_upload_stores_the_file(storage: StorageClient, fake_storage: FakeStorage) -> None:
    await storage.upload("results/me.jpg", b"jpeg", "image/jpeg")

    assert fake_storage.files["results/me.jpg"].content_type == "image/jpeg"


async def test_download_link_is_a_short_tool_store_link(storage: StorageClient, fake_storage: FakeStorage) -> None:
    fake_storage.add("results/me.jpg", b"jpeg")

    link = await storage.create_download_link("results/me.jpg")

    request = fake_storage.requests[-1]
    assert json.loads(request.content) == {
        "dev_slug": "dev", "tool_slug": "photoready", "user_slug": "user-1", "file_name": "results/me.jpg",
    }
    assert request.headers["authorization"] == "Bearer jwt-1"
    assert link == {
        "download_url": "https://api.test/v1/tool-download-links/code-results/me.jpg",
        "expires_at": "2026-12-04T12:00:00Z",
    }


async def test_download_link_for_missing_file(storage: StorageClient) -> None:
    with pytest.raises(FileNotFoundError, match="list_my_files"):
        await storage.create_download_link("results/none.jpg")


async def test_signed_storage_urls_never_get_the_jwt(storage: StorageClient, fake_storage: FakeStorage) -> None:
    await storage.upload("results/me.jpg", b"jpeg", "image/jpeg")
    await storage.download("results/me.jpg")

    storage_calls = [r for r in fake_storage.requests if r.url.host == STORAGE_HOST]
    assert storage_calls and all("authorization" not in r.headers for r in storage_calls)


async def test_upload_link_is_created_for_this_users_folder(storage: StorageClient, fake_storage: FakeStorage) -> None:
    link = await storage.create_upload_link()

    request = fake_storage.requests[-1]
    assert json.loads(request.content) == {"dev_slug": "dev", "tool_slug": "photoready", "user_slug": "user-1"}
    assert request.headers["authorization"] == "Bearer jwt-1"
    assert link["upload_url"] == "https://site.test/upload/link-token"


async def test_upload_link_refused_by_tool_store(storage: StorageClient, fake_storage: FakeStorage) -> None:
    fake_storage.status_override = 403

    with pytest.raises(PermissionError):
        await storage.create_upload_link()


async def test_delete(storage: StorageClient, fake_storage: FakeStorage) -> None:
    fake_storage.add("uploads/me.jpg", b"abc")

    await storage.delete("uploads/me.jpg")

    assert fake_storage.files == {}


@pytest.mark.parametrize(
    ("status", "error", "message"),
    [(401, PermissionError, "Sign in"), (403, PermissionError, "Sign in"), (500, RuntimeError, "HTTP 500")],
)
async def test_errors_are_explained(
    storage: StorageClient, fake_storage: FakeStorage, status: int, error: type[Exception], message: str
) -> None:
    fake_storage.status_override = status

    with pytest.raises(error, match=message):
        await storage.list_files()
