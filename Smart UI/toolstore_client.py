"""Calls Tool Store's Dev API, as the signed-in user or as someone who only has a share link."""

import os
from typing import Any

import httpx
from mcp.server.lowlevel.server import request_ctx

_TIMEOUT_SECONDS = 20
_UNAVAILABLE = "Smart UI can't reach its storage right now. Try again in a moment."


class ToolStoreError(ValueError):
    """Tool Store refused or couldn't do something. The message is safe to show."""

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


class ToolStoreClient:
    def __init__(self, api_url: str, transport: httpx.BaseTransport | None = None) -> None:
        self._http = httpx.Client(base_url=api_url.rstrip("/"), timeout=_TIMEOUT_SECONDS, transport=transport)

    def as_user(self, method: str, path: str, body: dict[str, Any] | None = None) -> httpx.Response:
        return self._send(method, path, body, _user_headers())

    def as_visitor(self, method: str, path: str, body: dict[str, Any] | None = None) -> httpx.Response:
        """Without any sign-in, so a visitor can never act as the owner."""
        return self._send(method, path, body, {})

    def _send(self, method: str, path: str, body: dict[str, Any] | None, headers: dict[str, str]) -> httpx.Response:
        try:
            response = self._http.request(method, path, json=body, headers=headers)
        except httpx.HTTPError as error:
            raise ToolStoreError(_UNAVAILABLE, 503) from error
        if response.is_error:
            raise _explain(response)
        return response


def _user_headers() -> dict[str, str]:
    """Pass on the sign-in Tool Store sent with this request; a local run uses TOOLSTORE_JWT instead."""
    context = request_ctx.get(None)
    incoming = context.request.headers if context and context.request else {}
    scheme, _, bearer = incoming.get("authorization", "").partition(" ")
    token = incoming.get("x-toolstore-jwt") or (bearer.strip() if scheme.lower() == "bearer" else "")
    token = token or os.getenv("TOOLSTORE_JWT", "").strip()
    if not token:
        raise ToolStoreError("Sign in to Tool Store to use Smart UI.", 401)
    headers = {"Authorization": f"Bearer {token}"}
    if internal_token := incoming.get("x-internal-token"):
        headers["X-Internal-Token"] = internal_token
    return headers


def _explain(response: httpx.Response) -> ToolStoreError:
    status = response.status_code
    if status == 401:
        return ToolStoreError("Your Tool Store sign-in has ended. Sign in again.", status)
    if status == 422:
        return ToolStoreError("That is too long or has a value that can't be saved.", 400)
    try:
        body = response.json()
        # Tool Store puts some errors at the top level and the others under "detail".
        message = body.get("message") or body["detail"]["message"]
    except (ValueError, KeyError, TypeError, AttributeError):
        message = None
    return ToolStoreError(message, status) if message and status < 500 else ToolStoreError(_UNAVAILABLE, 503)
