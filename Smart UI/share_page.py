"""The public web page behind a share link, and the two calls it makes."""

import json
from collections.abc import Callable
from typing import Any

from mcp.server.fastmcp import FastMCP
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response

from constants import MAX_ENTRY_BYTES, SHARE_PATH
from sharing import ShareService
from toolstore_client import ToolStoreError

_PRIVATE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex"}
_PAGE_HEADERS = _PRIVATE | {
    "X-Content-Type-Options": "nosniff",
    # The page is one file, so its code and styles are inline; it may talk only to this server.
    "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
}


def register_share_page(server: FastMCP, shares: ShareService, page: str) -> None:
    @server.custom_route(SHARE_PATH, methods=["GET"])
    async def show_page(_: Request) -> Response:
        return HTMLResponse(page, headers=_PAGE_HEADERS)

    @server.custom_route(f"{SHARE_PATH}/data", methods=["GET"])
    async def read_app(request: Request) -> Response:
        return await _respond(lambda: shares.open(request.path_params["token"]))

    @server.custom_route(f"{SHARE_PATH}/entries", methods=["POST"])
    async def add_entry(request: Request) -> Response:
        body = await _read_body(request)
        if body is None:
            return _problem(413, "That entry is too long.")
        return await _respond(lambda: shares.submit(request.path_params["token"], _answers(body)))


async def _respond(action: Callable[[], dict[str, Any]]) -> Response:
    try:
        view = await run_in_threadpool(action)
    except ToolStoreError as error:
        return _problem(error.status, str(error))
    except ValueError as error:
        return _problem(400, str(error))
    return JSONResponse(view, headers=_PRIVATE)


def _problem(status: int, message: str) -> Response:
    return JSONResponse({"message": message}, status_code=status, headers=_PRIVATE)


async def _read_body(request: Request) -> bytes | None:
    """None once the body passes the limit, so a huge one is never held in memory."""
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_ENTRY_BYTES:
            return None
    return body


def _answers(body: bytes) -> dict[str, Any]:
    try:
        answers = json.loads(body)
    except (ValueError, RecursionError):
        answers = None
    if not isinstance(answers, dict):
        raise ValueError("The entry could not be read.")
    return answers
