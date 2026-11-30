"""Tool Store Developer API client: the current user's identity and their Cartwise user data."""

import base64
import binascii
import json
import logging
from dataclasses import dataclass
from typing import Any

import httpx
from mcp.server.lowlevel.server import request_ctx

from constants import HTTP_TIMEOUT_SECONDS, require_env

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class UserIdentity:
    jwt: str
    user_id: str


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
    # A valid JWT must not be pointed at another user's data.
    if jwt_user_id and header_user_id and jwt_user_id != header_user_id:
        raise PermissionError("The user id header does not match the signed-in user.")
    return UserIdentity(jwt=jwt, user_id=jwt_user_id or header_user_id or require_env("TOOLSTORE_USER_ID"))


class ToolStoreClient:
    """Reads and writes one user's Cartwise data document."""

    def __init__(self, identity: UserIdentity, http: httpx.AsyncClient) -> None:
        self._identity = identity
        self._http = http
        self._api_base = require_env("TOOLSTORE_API_BASE").rstrip("/")
        self._dev_slug = require_env("TOOLSTORE_DEV_SLUG")
        self._tool_slug = require_env("TOOLSTORE_TOOL_SLUG")
        self._user_data_url = f"{self._api_base}/tool-user-data/{self._dev_slug}/{self._tool_slug}/user/{identity.user_id}"

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._identity.jwt}"}

    async def get_user_data(self) -> dict[str, Any]:
        resp = await self._http.get(self._user_data_url, headers=self._headers(), timeout=HTTP_TIMEOUT_SECONDS)
        if resp.status_code == 404:
            return {}
        _raise_for_status(resp, "read")
        return (resp.json() or {}).get("data") or {}

    async def save_user_data(self, data: dict[str, Any]) -> None:
        """Replace the user's whole data document, creating it on first save."""
        resp = await self._http.put(self._user_data_url, json={"data": data}, headers=self._headers(), timeout=HTTP_TIMEOUT_SECONDS)
        if resp.status_code == 404:
            resp = await self._create_user_data(data)
        _raise_for_status(resp, "save")

    async def _create_user_data(self, data: dict[str, Any]) -> httpx.Response:
        payload = {
            "dev_slug": self._dev_slug,
            "tool_slug": self._tool_slug,
            "user_id": self._identity.user_id,
            "data": data,
        }
        return await self._http.post(
            f"{self._api_base}/tool-user-data/", json=payload, headers=self._headers(), timeout=HTTP_TIMEOUT_SECONDS
        )


def _raise_for_status(resp: httpx.Response, action: str) -> None:
    if not resp.is_error:
        return
    logger.error("Tool Store user data %s failed", action, extra={"status_code": resp.status_code})
    if resp.status_code in (401, 403):
        raise PermissionError("Your Tool Store sign-in has expired or is not allowed here. Sign in to Tool Store again.")
    raise RuntimeError(f"Could not {action} Cartwise data in Tool Store (HTTP {resp.status_code}). Try again shortly.")
