"""Open MCP sessions to the shops: one per user per shop, reused for every tool call, as Swiggy asks."""

import asyncio
import logging
import time
from collections.abc import Callable

import anyio
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import McpError
from mcp.types import CONNECTION_CLOSED, CallToolResult

from constants import (
    CONNECTION_CLOSE_WAIT_SECONDS,
    DEFAULT_RETRY_AFTER_SECONDS,
    HTTP_TIMEOUT_SECONDS,
    SHOP_CONNECTION_IDLE_SECONDS,
    SHOP_READ_TIMEOUT_SECONDS,
    Shop,
)
from shops import mcp_url

logger = logging.getLogger(__name__)


class ShopHttpError(Exception):
    """The shop refused a request (status 401, 429, ...) or the connection dropped (status None)."""

    def __init__(self, status: int | None, retry_after: float = DEFAULT_RETRY_AFTER_SECONDS) -> None:
        super().__init__(status)
        self.status = status
        self.retry_after = retry_after


class ShopConnection:
    """One live MCP session. A dedicated task owns the transport, because it must be opened and closed in one task."""

    def __init__(self, url: str, token: str, transport: httpx.AsyncBaseTransport | None, clock: Callable[[], float]) -> None:
        self.token = token
        self.last_used = clock()
        # Setup calls already run on this session (e.g. Zepto's selected address), so they aren't repeated.
        self.applied_setup: str | None = None
        self._url = url
        self._transport = transport
        self._clock = clock
        self._session: ClientSession | None = None
        self._failure: Exception | None = None
        self._ready = anyio.Event()
        self._stop = anyio.Event()
        self._finished = anyio.Event()
        self._task: asyncio.Task[None] | None = None

    @property
    def alive(self) -> bool:
        return self._session is not None and not self._finished.is_set()

    async def open(self) -> None:
        self._task = asyncio.create_task(self._run())
        await self._ready.wait()
        if self._session is None:
            raise _failure_error(self._failure)

    async def call_tool(self, tool: str, arguments: dict) -> CallToolResult:
        session = self._session
        if session is None:
            raise ShopHttpError(None)
        self.last_used = self._clock()
        outcome: dict[str, CallToolResult | McpError] = {}
        # The SDK can't always tell a waiting call that the connection died, so watch for that ourselves.
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(self._call_into, session, tool, arguments, outcome, tasks.cancel_scope)
            tasks.start_soon(self._stop_when_finished, tasks.cancel_scope)
        if "result" in outcome:
            return outcome["result"]
        error = outcome.get("error")
        if error is not None and error.error.code != CONNECTION_CLOSED:
            raise error
        if not self._finished.is_set():
            with anyio.move_on_after(CONNECTION_CLOSE_WAIT_SECONDS):
                await self._finished.wait()
        # Still open means the shop itself answered -32000, which Swiggy uses for "too many requests".
        raise _failure_error(self._failure) if self._finished.is_set() else ShopHttpError(429)

    async def _call_into(
        self,
        session: ClientSession,
        tool: str,
        arguments: dict,
        outcome: dict[str, CallToolResult | McpError],
        scope: anyio.CancelScope,
    ) -> None:
        try:
            outcome["result"] = await session.call_tool(tool, arguments)
        except McpError as err:
            outcome["error"] = err
        finally:
            scope.cancel()

    async def _stop_when_finished(self, scope: anyio.CancelScope) -> None:
        await self._finished.wait()
        scope.cancel()

    async def close(self) -> None:
        self._stop.set()
        if self._task is not None:
            await self._task

    async def _run(self) -> None:
        timeout = httpx.Timeout(HTTP_TIMEOUT_SECONDS, read=SHOP_READ_TIMEOUT_SECONDS)
        headers = {"Authorization": f"Bearer {self.token}"}
        try:
            async with (
                httpx.AsyncClient(headers=headers, timeout=timeout, transport=self._transport) as http,
                streamable_http_client(self._url, http_client=http) as (read, write, _),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                self._session = session
                self._ready.set()
                await self._stop.wait()
        except Exception as exc:
            self._failure = exc
        finally:
            self._session = None
            self._ready.set()
            self._finished.set()


class ShopConnections:
    """Keeps one connection per (user, shop); replaces it when the token changes or it dies, closes it when idle."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None, clock: Callable[[], float] = time.time) -> None:
        self._transport = transport
        self._clock = clock
        self._open: dict[tuple[str, Shop], ShopConnection] = {}
        self._locks: dict[tuple[str, Shop], anyio.Lock] = {}
        self._busy_until: dict[tuple[str, Shop], float] = {}

    def back_off(self, shop: Shop, user_id: str, seconds: float) -> None:
        """Refuse new calls for this user and shop for a while, so a busy shop isn't hit again right away."""
        key = (user_id, shop)
        self._busy_until[key] = max(self._busy_until.get(key, 0.0), self._clock() + seconds)

    async def get(self, shop: Shop, user_id: str, token: str) -> ShopConnection:
        key = (user_id, shop)
        wait = self._busy_until.get(key, 0.0) - self._clock()
        if wait > 0:
            raise ShopHttpError(429, wait)
        await self._close_idle()
        async with self._locks.setdefault(key, anyio.Lock()):
            current = self._open.pop(key, None)
            if current is not None and current.alive and current.token == token:
                self._open[key] = current
                return current
            if current is not None:
                await current.close()
            connection = ShopConnection(mcp_url(shop), token, self._transport, self._clock)
            await connection.open()
            self._open[key] = connection
            logger.info("Opened shop connection", extra={"shop": shop.value})
            return connection

    async def close_all(self) -> None:
        for key in list(self._open):
            await self._open.pop(key).close()

    async def _close_idle(self) -> None:
        cutoff = self._clock() - SHOP_CONNECTION_IDLE_SECONDS
        for key, connection in list(self._open.items()):
            if connection.last_used < cutoff or not connection.alive:
                del self._open[key]
                await connection.close()


def _failure_error(failure: BaseException | None) -> ShopHttpError:
    response = _http_error_response(failure) if failure is not None else None
    if response is None:
        if failure is not None:
            logger.warning("Shop connection lost: %s", type(failure).__name__)
        return ShopHttpError(None)
    return ShopHttpError(response.status_code, _retry_after_seconds(response))


def _http_error_response(exc: BaseException) -> httpx.Response | None:
    """The shop's HTTP error response, looking inside the ExceptionGroup the MCP client raises."""
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response
    for inner in getattr(exc, "exceptions", ()):
        response = _http_error_response(inner)
        if response is not None:
            return response
    return None


def _retry_after_seconds(response: httpx.Response) -> float:
    try:
        return max(0.0, float(response.headers.get("retry-after", DEFAULT_RETRY_AFTER_SECONDS)))
    except ValueError:
        return DEFAULT_RETRY_AFTER_SECONDS
