"""Calls tools on a shop's official MCP server with the user's saved login, retrying only when that is safe."""

import json
import logging
from collections.abc import Sequence
from typing import Any

import anyio
from mcp.shared.exceptions import McpError
from mcp.types import CallToolResult

from catalog import ToolCall
from constants import MAX_RETRY_AFTER_SECONDS, SHOP_BUSY_BACKOFF_SECONDS, Shop
from shop_connections import ShopConnections, ShopHttpError
from shop_sessions import ShopSessions
from toolstore_client import UserIdentity

logger = logging.getLogger(__name__)


class ShopToolError(RuntimeError):
    """The shop's MCP server answered, but with an error."""


class ShopClient:
    def __init__(self, sessions: ShopSessions, connections: ShopConnections) -> None:
        self._sessions = sessions
        self._connections = connections

    async def call(
        self,
        shop: Shop,
        identity: UserIdentity,
        tool: str,
        arguments: dict[str, Any],
        *,
        setup: Sequence[ToolCall] = (),
        retry: bool = True,
    ) -> dict[str, Any]:
        """Call one shop tool; see call_many."""
        return (await self.call_many(shop, identity, [(tool, arguments)], setup=setup, retry=retry))[0]

    async def call_many(
        self,
        shop: Shop,
        identity: UserIdentity,
        calls: Sequence[ToolCall],
        *,
        setup: Sequence[ToolCall] = (),
        retry: bool = True,
    ) -> list[dict[str, Any]]:
        """Run calls in order on the user's one session, after the setup calls (e.g. Zepto's address selection).

        With retry, a 401 refreshes the login, a 429 waits briefly and a dropped connection reopens, once.
        """
        first_tool = calls[0][0]
        try:
            return await self._call_once(shop, identity, calls, setup)
        except ShopHttpError as failure:
            if not retry or not await self._recover(shop, identity, failure):
                raise self._give_up(shop, identity, first_tool, failure) from failure
        except McpError as err:
            raise _mcp_error(shop, first_tool, err) from err
        try:
            return await self._call_once(shop, identity, calls, setup)
        except ShopHttpError as failure:
            raise self._give_up(shop, identity, first_tool, failure) from failure
        except McpError as err:
            raise _mcp_error(shop, first_tool, err) from err

    def _give_up(self, shop: Shop, identity: UserIdentity, tool: str, failure: ShopHttpError) -> ShopToolError:
        if failure.status == 429:
            wait = max(failure.retry_after, SHOP_BUSY_BACKOFF_SECONDS)
            self._connections.back_off(shop, identity.user_id, wait)
            failure = ShopHttpError(429, wait)
        return _http_error(shop, tool, failure)

    async def _recover(self, shop: Shop, identity: UserIdentity, failure: ShopHttpError) -> bool:
        """Prepare for one retry; False when this error can't be fixed by retrying."""
        if failure.status is None:
            return True
        if failure.status == 401:
            # A new token makes the pool open a fresh connection for the retry.
            await self._sessions.access_token(shop, identity, force_refresh=True)
            return True
        if failure.status == 429 and failure.retry_after <= MAX_RETRY_AFTER_SECONDS:
            await anyio.sleep(failure.retry_after)
            return True
        return False

    async def _call_once(
        self, shop: Shop, identity: UserIdentity, calls: Sequence[ToolCall], setup: Sequence[ToolCall]
    ) -> list[dict[str, Any]]:
        token = await self._sessions.access_token(shop, identity)
        connection = await self._connections.get(shop, identity.user_id, token)
        setup_key = json.dumps(list(setup), sort_keys=True)
        # The session keeps what setup chose, so it only runs again when it changes or the session is new.
        if setup and connection.applied_setup != setup_key:
            for setup_tool, setup_arguments in setup:
                parse_tool_result(shop, setup_tool, await connection.call_tool(setup_tool, setup_arguments))
            connection.applied_setup = setup_key
        return [parse_tool_result(shop, tool, await connection.call_tool(tool, arguments)) for tool, arguments in calls]


def parse_tool_result(shop: Shop, tool: str, result: CallToolResult) -> dict[str, Any]:
    """The tool's JSON body, or a ShopToolError carrying the shop's own message."""
    text = " ".join(getattr(block, "text", "") for block in result.content).strip()
    if result.isError:
        logger.warning("Shop tool failed", extra={"shop": shop.value, "tool": tool})
        raise ShopToolError(f"{shop.value} {tool} failed: {text or 'no details given'}")
    body = result.structuredContent or _json_or_none(text)
    if not isinstance(body, dict):
        raise ShopToolError(f"{shop.value} {tool} returned an unexpected response.")
    if body.get("success") is False:
        message = (body.get("error") or {}).get("message") or "no details given"
        raise ShopToolError(f"{shop.value} {tool} failed: {message}")
    return body


def _http_error(shop: Shop, tool: str, failure: ShopHttpError) -> ShopToolError:
    logger.warning("Shop HTTP error", extra={"shop": shop.value, "tool": tool, "status_code": failure.status})
    if failure.status is None:
        return ShopToolError(f"Lost the connection to {shop.value}. Try again in a moment.")
    # Swiggy uses 419 when it has revoked the session.
    if failure.status in (401, 419):
        return ShopToolError(f"Your {shop.value} login is no longer valid. Run connect_shop to log in again.")
    if failure.status == 429:
        return ShopToolError(f"{shop.value} is busy right now. Try again in about {failure.retry_after:.0f} seconds.")
    return ShopToolError(f"{shop.value} {tool} failed with HTTP {failure.status}. Try again shortly.")


def _mcp_error(shop: Shop, tool: str, err: McpError) -> ShopToolError:
    """The shop's MCP server refused the request; never retried, since the shop may have acted on it."""
    logger.warning("Shop MCP error", extra={"shop": shop.value, "tool": tool, "code": err.error.code})
    return ShopToolError(f"{shop.value} {tool} failed: {err.error.message or 'no details given'}")


def _json_or_none(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return None
