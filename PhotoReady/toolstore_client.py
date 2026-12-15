"""Tool Store Developer API client: the current user's identity and their PhotoReady storage."""

import base64
import binascii
import json
import logging
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import quote

import httpx
from mcp.server.lowlevel.server import request_ctx

from constants import (
    FILE_TRANSFER_TIMEOUT_SECONDS,
    HTTP_TIMEOUT_SECONDS,
    MAX_INPUT_BYTES,
    require_env,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class UserIdentity:
    jwt: str
    user_id: str


@dataclass(frozen=True)
class StoredFile:
    name: str
    size_bytes: int
    content_type: str
    created_at: datetime


def _request_header(name: str) -> str:
    """Read a header from the active MCP HTTP request, or '' outside a request."""
    ctx = request_ctx.get(None)
    if ctx is None or ctx.request is None:
        return ""
    return str(ctx.request.headers.get(name) or "").strip()


def _resolve_jwt() -> str:
    jwt = _request_header("X-Toolstore-JWT")
    if jwt:
        return jwt
    auth = _request_header("Authorization")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return require_env("TOOLSTORE_JWT")


def user_id_from_jwt(jwt: str) -> str:
    """Read the user id claim from a JWT payload; the Dev API verifies the signature."""
    parts = jwt.split(".")
    if len(parts) < 2:
        return ""
    try:
        claims = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    except (binascii.Error, ValueError):
        return ""
    if not isinstance(claims, dict):
        return ""
    return next((str(claims[key]).strip() for key in ("user_id", "sub", "uid") if claims.get(key)), "")


def current_identity() -> UserIdentity:
    """Identity of the user behind the current MCP call (host headers first, then env)."""
    jwt = _resolve_jwt()
    jwt_user_id = user_id_from_jwt(jwt)
    header_user_id = _request_header("X-Toolstore-User-Id")
    # A valid JWT must not be pointed at another user's files.
    if jwt_user_id and header_user_id and jwt_user_id != header_user_id:
        raise PermissionError("The user id header does not match the signed-in user.")
    return UserIdentity(jwt=jwt, user_id=jwt_user_id or header_user_id or require_env("TOOLSTORE_USER_ID"))


class StorageClient:
    """One user's PhotoReady files in Tool Store storage."""

    def __init__(self, identity: UserIdentity, http: httpx.AsyncClient) -> None:
        self._identity = identity
        self._http = http
        self._dev_api = require_env("TOOLSTORE_API_BASE").rstrip("/")
        self._api = f"{self._dev_api}/tool-storage"
        self._dev_slug = require_env("TOOLSTORE_DEV_SLUG")
        self._tool_slug = require_env("TOOLSTORE_TOOL_SLUG")
        self._owner_path = f"{self._dev_slug}/{self._tool_slug}/{identity.user_id}"

    async def list_files(self) -> list[StoredFile]:
        resp = await self._http.get(f"{self._api}/list/{self._owner_path}", headers=self._auth(), timeout=HTTP_TIMEOUT_SECONDS)
        _raise_for_status(resp, "list your files")
        return [_stored_file(entry) for entry in (resp.json() or {}).get("files", [])]

    async def download(self, name: str) -> bytes:
        info = await self._file_info(name)
        if int(info.get("file_size") or 0) > MAX_INPUT_BYTES:
            raise ValueError(f"{name} is larger than {MAX_INPUT_BYTES // (1024 * 1024)} MB. Upload a smaller file.")
        # Signed storage URLs carry their own access; the user's JWT must never be sent there.
        resp = await self._http.get(info["download_url"], timeout=FILE_TRANSFER_TIMEOUT_SECONDS)
        _raise_for_status(resp, "download the file")
        return resp.content

    async def upload(self, name: str, data: bytes, content_type: str) -> None:
        """Store a file in the user's folder."""
        body = {
            "dev_slug": self._dev_slug,
            "tool_slug": self._tool_slug,
            "user_slug": self._identity.user_id,
            "file_name": name,
            "content_type": content_type,
        }
        resp = await self._http.post(
            f"{self._api}/generate-upload-url", json=body, headers=self._auth(), timeout=HTTP_TIMEOUT_SECONDS
        )
        _raise_for_status(resp, "prepare the upload")
        put = await self._http.put(
            resp.json()["upload_url"], content=data, headers={"Content-Type": content_type},
            timeout=FILE_TRANSFER_TIMEOUT_SECONDS,
        )
        _raise_for_status(put, "upload the file")

    async def create_download_link(self, name: str) -> dict:
        """Short Tool Store link to one file; unlike a signed storage URL it survives chat apps adding tags to it."""
        body = {
            "dev_slug": self._dev_slug,
            "tool_slug": self._tool_slug,
            "user_slug": self._identity.user_id,
            "file_name": name,
        }
        resp = await self._http.post(
            f"{self._dev_api}/tool-download-links", json=body, headers=self._auth(), timeout=HTTP_TIMEOUT_SECONDS
        )
        if resp.status_code == 404:
            raise FileNotFoundError(f"There is no file named {name}. Use list_my_files to see your files.")
        _raise_for_status(resp, "create a download link")
        return resp.json()

    async def create_upload_link(self) -> dict:
        """One-time link for this user to upload files into their PhotoReady folder from any device."""
        body = {"dev_slug": self._dev_slug, "tool_slug": self._tool_slug, "user_slug": self._identity.user_id}
        resp = await self._http.post(
            f"{self._dev_api}/tool-upload-links", json=body, headers=self._auth(), timeout=HTTP_TIMEOUT_SECONDS
        )
        _raise_for_status(resp, "create an upload link")
        return resp.json()

    async def delete(self, name: str) -> None:
        resp = await self._http.delete(
            f"{self._api}/delete/{self._owner_path}/{quote(name)}", headers=self._auth(), timeout=HTTP_TIMEOUT_SECONDS
        )
        if resp.status_code != 404:
            _raise_for_status(resp, "delete the file")

    async def _file_info(self, name: str) -> dict:
        resp = await self._http.get(
            f"{self._api}/download/{self._owner_path}/{quote(name)}", headers=self._auth(), timeout=HTTP_TIMEOUT_SECONDS
        )
        if resp.status_code == 404:
            raise FileNotFoundError(f"There is no file named {name}. Use list_my_files to see your files.")
        _raise_for_status(resp, "find the file")
        return resp.json()

    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._identity.jwt}"}


def _stored_file(entry: dict) -> StoredFile:
    return StoredFile(
        name=str(entry["file_name"]),
        size_bytes=int(entry.get("file_size") or 0),
        content_type=str(entry.get("content_type") or ""),
        created_at=datetime.fromisoformat(str(entry["created_at"])),
    )


def _raise_for_status(resp: httpx.Response, action: str) -> None:
    if not resp.is_error:
        return
    logger.error("Tool Store storage call failed", extra={"action": action, "status_code": resp.status_code})
    if resp.status_code in (401, 403):
        raise PermissionError("Your AiToolStore sign-in has expired or is not allowed here. Sign in to AiToolStore again.")
    raise RuntimeError(f"AiToolStore storage could not {action} (HTTP {resp.status_code}). Try again shortly.")
