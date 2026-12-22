import logging
import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from urllib.parse import quote

import requests

# Treat a token as expired slightly early so it doesn't lapse mid-request.
_EXPIRY_BUFFER_SECONDS = 15


def _parse_expiry_timestamp(exp_value: Any) -> Optional[float]:
    """Parse expiry values from epoch seconds or ISO datetime strings."""
    try:
        return float(exp_value)
    except (TypeError, ValueError):
        pass
    try:
        raw = str(exp_value).strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt_value = datetime.fromisoformat(raw)
        if dt_value.tzinfo is None:
            dt_value = dt_value.replace(tzinfo=timezone.utc)
        return dt_value.timestamp()
    except ValueError:
        return None


def _token_still_valid(exp_value: Any) -> bool:
    # No stored expiry: trust the token; a 401 from the provider then forces a refresh.
    if exp_value in (None, ""):
        return True
    exp_ts = _parse_expiry_timestamp(exp_value)
    # Unknown expiry format: treat as expired so the refresh path runs.
    if exp_ts is None:
        return False
    return time.time() < (exp_ts - _EXPIRY_BUFFER_SECONDS)


def _expiry_from_refresh(fresh: Dict[str, Any]) -> Optional[str]:
    if fresh.get("expiry") or fresh.get("expires_at"):
        return str(fresh.get("expiry") or fresh.get("expires_at"))
    expires_in = fresh.get("expires_in")
    if isinstance(expires_in, (int, float)):
        return str(time.time() + float(expires_in))
    return None


def _request_header(name: str) -> str:
    """Read an HTTP header from the active MCP streamable-http request, if any."""
    try:
        from mcp.server.lowlevel.server import request_ctx

        ctx = request_ctx.get(None)
        if ctx is None or ctx.request is None:
            return ""
        return str(ctx.request.headers.get(name) or "").strip()
    except Exception:
        return ""


def _resolve_jwt() -> str:
    jwt = _request_header("X-Toolstore-JWT")
    if jwt:
        return jwt
    auth = _request_header("Authorization")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return os.getenv("TOOLSTORE_JWT", "")


class ToolStoreClient:
    """Client for interacting with the Tool Store Developer API.

    Responsibilities:
    - Retrieve per-user tool data (e.g., stored OAuth tokens) using the Firebase JWT.
    - Upload files to Tool Store Storage via direct upload or presigned URL.

    Environment variables:
    - TOOLSTORE_API_BASE: Base URL for the Developer API.
    - TOOLSTORE_JWT: Firebase JWT for the current user session.
    - TOOLSTORE_DEV_SLUG, TOOLSTORE_TOOL_SLUG: Identify the tool namespace.
    - TOOLSTORE_USER_ID, TOOLSTORE_USER_SLUG: Identify the current user.
    - TOOLSTORE_OAUTH_TOKEN_ENDPOINT (optional): Endpoint for exchanging refresh tokens.
    """

    def __init__(
        self,
        *,
        jwt: Optional[str] = None,
        user_id: Optional[str] = None,
        user_slug: Optional[str] = None,
    ) -> None:
        self.api_base = os.getenv("TOOLSTORE_API_BASE", "https://api.toolstore.com/dev_api/v1").rstrip("/")
        self._env_dev_slug = os.getenv("TOOLSTORE_DEV_SLUG", "")
        self._env_tool_slug = os.getenv("TOOLSTORE_TOOL_SLUG", "")
        self._env_user_id = os.getenv("TOOLSTORE_USER_ID", "")
        self._env_user_slug = os.getenv("TOOLSTORE_USER_SLUG", "")
        env_endpoint = os.getenv("TOOLSTORE_OAUTH_TOKEN_ENDPOINT", "").strip()
        # Default to the Dev API standard refresh endpoint if not explicitly set
        self.oauth_token_endpoint = env_endpoint or f"{self.api_base}/tool-auth/refresh"

    @property
    def jwt(self) -> str:
        return _resolve_jwt()

    @property
    def dev_slug(self) -> str:
        return self._env_dev_slug

    @property
    def tool_slug(self) -> str:
        return self._env_tool_slug

    @property
    def user_id(self) -> str:
        return _request_header("X-Toolstore-User-Id") or self._env_user_id

    @property
    def user_slug(self) -> str:
        return _request_header("X-Toolstore-User-Slug") or self._env_user_slug

    # ------------------------
    # Internal helpers
    # ------------------------
    def _auth_headers(self) -> Dict[str, str]:
        if not self.jwt:
            raise RuntimeError(
                "Missing TOOLSTORE_JWT. Please run activation and ensure the Tool Store host injects user auth."
            )
        headers = {"Authorization": f"Bearer {self.jwt}", "Content-Type": "application/json"}
        # Forward the execution-plane token so the in-cluster Dev API can verify
        # the call came via MCP → Tool Router → tool (not a random pod).
        internal_token = _request_header("X-Internal-Token")
        if internal_token:
            headers["X-Internal-Token"] = internal_token
        return headers

    def _require_identities(self) -> None:
        missing = [
            name
            for name, value in (
                ("TOOLSTORE_DEV_SLUG", self.dev_slug),
                ("TOOLSTORE_TOOL_SLUG", self.tool_slug),
                ("TOOLSTORE_USER_ID", self.user_id),
                ("TOOLSTORE_USER_SLUG", self.user_slug),
            )
            if not value
        ]
        if missing:
            raise RuntimeError(f"Missing environment variables: {', '.join(missing)}")

    # ------------------------
    # Tool User Data
    # ------------------------
    def get_user_data(self) -> Dict[str, Any]:
        """Fetch tool user data for the current user.

        Returns:
            Dict containing user-specific data for this tool.

        Raises:
            RuntimeError: if required identities or auth are missing, or API errors occur.
        """
        self._require_identities()
        url = (
            f"{self.api_base}/tool-user-data/{self.dev_slug}/{self.tool_slug}/user/{self.user_id}"
        )
        resp = requests.get(url, headers=self._auth_headers(), timeout=20)
        if resp.status_code == 404:
            return {}
        if not resp.ok:
            raise RuntimeError(f"Failed to get user data: {resp.status_code} {resp.text}")
        data = resp.json()
        # API may wrap data; support both raw dict and {data: {...}}
        return data.get("data", data)

    def update_user_data(self, new_data: Dict[str, Any]) -> Dict[str, Any]:
        """Replace or merge tool user data for the current user.

        This operation issues a PUT to the Tool User Data endpoint. The server-side
        may either replace or merge depending on implementation. Callers should
        send the complete desired data object.

        Args:
            new_data: The full data document to store for the user.

        Returns:
            The updated data document as returned by the API.
        """
        self._require_identities()
        url = (
            f"{self.api_base}/tool-user-data/{self.dev_slug}/{self.tool_slug}/user/{self.user_id}"
        )
        resp = requests.put(url, json=new_data, headers=self._auth_headers(), timeout=20)
        if not resp.ok:
            raise RuntimeError(f"Failed to update user data: {resp.status_code} {resp.text}")
        data = resp.json()
        return data.get("data", data)

    def get_oauth_access_token(self, provider: str = "google", force_refresh: bool = False) -> str:
        """Return the provider's access token from user data, refreshing it when expired.

        `force_refresh` skips the expiry check; use it after the provider rejected the stored token.
        """
        user_data = self.get_user_data()
        stored = (user_data.get("oauth") or {}).get(provider) or {}
        access_token = stored.get("access_token")
        expiry = stored.get("expiry") or stored.get("expires_at")

        if access_token and not force_refresh and _token_still_valid(expiry):
            return access_token
        if self.oauth_token_endpoint and stored.get("refresh_token"):
            return self._refresh_access_token(provider, user_data)
        if not access_token:
            raise RuntimeError("Missing access token. Please connect your account in activation.")
        raise RuntimeError("Access token expired. Please re-connect your account.")

    def _refresh_access_token(self, provider: str, user_data: Dict[str, Any]) -> str:
        """Exchange the stored refresh token for a new access token and save it back to user data."""
        oauth = dict(user_data.get("oauth") or {})
        stored = dict(oauth.get(provider) or {})
        payload = {
            "provider": provider,
            "refresh_token": stored.get("refresh_token"),
            "dev_slug": self.dev_slug,
            "tool_slug": self.tool_slug,
            "user_id": self.user_id,
            "user_slug": self.user_slug,
        }
        resp = requests.post(self.oauth_token_endpoint, json=payload, headers=self._auth_headers(), timeout=30)
        if not resp.ok:
            raise RuntimeError(f"Token refresh failed: {resp.status_code} {resp.text}. Please re-connect your account.")
        fresh = resp.json() or {}
        new_access = fresh.get("access_token") or fresh.get("id_token")
        if not new_access:
            raise RuntimeError("Token refresh did not return access_token. Please re-connect your account.")

        stored["access_token"] = new_access
        new_expiry = _expiry_from_refresh(fresh)
        if new_expiry is not None:
            stored["expiry"] = new_expiry
        oauth[provider] = stored
        try:
            self.update_user_data({**user_data, "oauth": oauth})
        except RuntimeError as exc:
            # The new token still works for this call; it is just fetched again next time.
            logging.getLogger(__name__).warning("Could not save refreshed token: %s", exc)
        return new_access

    # ------------------------
    # Storage
    # ------------------------
    def upload_file(self, file_name: str, content: bytes, content_type: str = "text/csv") -> Dict[str, Any]:
        """Upload a file to Tool Store storage using presigned URL flow.

        Args:
            file_name: Target file name.
            content: File content as bytes.
            content_type: MIME type.

        Returns:
            Dict with storage metadata, including storage path and download URL if provided.
        """
        self._require_identities()
        # 1) Request presigned URL
        gen_url = f"{self.api_base}/tool-storage/generate-upload-url"
        payload = {
            "dev_slug": self.dev_slug,
            "tool_slug": self.tool_slug,
            "user_slug": self.user_slug,
            "file_name": file_name,
            "content_type": content_type,
        }
        resp = requests.post(gen_url, json=payload, headers=self._auth_headers(), timeout=20)
        if not resp.ok:
            raise RuntimeError(
                f"Failed to generate upload URL: {resp.status_code} {resp.text}"
            )
        info = resp.json()
        upload_url = info.get("upload_url") or info.get("url")
        # The Dev API names this field file_path.
        storage_path = info.get("file_path") or info.get("storage_path")
        if not upload_url:
            raise RuntimeError("Upload URL not returned by Tool Store.")

        # 2) PUT content to presigned URL
        put_headers = {"Content-Type": content_type}
        put_resp = requests.put(upload_url, data=content, headers=put_headers, timeout=60)
        if not (200 <= put_resp.status_code < 300):
            raise RuntimeError(
                f"Failed to upload file to storage: {put_resp.status_code} {put_resp.text}"
            )

        return {
            "storage_path": storage_path,
            "file_name": file_name,
            "content_type": content_type,
            "upload_url": upload_url,
        }

    def get_download_url(self, file_name: str) -> str:
        """Get a presigned download URL for a file in Tool Store storage."""
        self._require_identities()
        url = (
            f"{self.api_base}/tool-storage/download/{self.dev_slug}/{self.tool_slug}/{self.user_slug}/"
            f"{quote(file_name, safe='/')}"
        )
        resp = requests.get(url, headers=self._auth_headers(), timeout=20)
        if not resp.ok:
            raise RuntimeError(f"Failed to get download URL: {resp.status_code} {resp.text}")
        data = resp.json()
        return data.get("download_url") or data.get("url") or ""
