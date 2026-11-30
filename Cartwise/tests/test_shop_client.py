import pytest
from mcp.shared.exceptions import McpError
from mcp.types import CallToolResult, ErrorData, TextContent

import shop_client
from constants import Shop
from shop_client import ShopClient, ShopToolError, parse_tool_result
from shop_connections import ShopHttpError
from toolstore_client import UserIdentity

pytestmark = pytest.mark.anyio

_IDENTITY = UserIdentity(jwt="jwt-1", user_id="user-1")


def _result(text: str, *, is_error: bool = False, structured: dict | None = None) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=text)], isError=is_error, structuredContent=structured)


def test_structured_content_is_preferred() -> None:
    assert parse_tool_result(Shop.INSTAMART, "t", _result("ignored", structured={"a": 1})) == {"a": 1}


def test_json_text_is_parsed_when_there_is_no_structured_content() -> None:
    assert parse_tool_result(Shop.INSTAMART, "t", _result('{"a": 2}')) == {"a": 2}


def test_tool_errors_carry_the_shop_message() -> None:
    with pytest.raises(ShopToolError, match="instamart search_products failed: address missing"):
        parse_tool_result(Shop.INSTAMART, "search_products", _result("address missing", is_error=True))


def test_success_false_bodies_are_errors() -> None:
    body = {"success": False, "error": {"message": "Store closed"}}
    with pytest.raises(ShopToolError, match="Store closed"):
        parse_tool_result(Shop.INSTAMART, "t", _result("", structured=body))


def test_non_json_text_is_an_unexpected_response() -> None:
    with pytest.raises(ShopToolError, match="unexpected response"):
        parse_tool_result(Shop.INSTAMART, "t", _result("hello"))


class FakeSessions:
    """Hands out acc-1, then acc-2 after a forced refresh."""

    def __init__(self) -> None:
        self.forced_refreshes = 0

    async def access_token(self, shop, identity, force_refresh: bool = False) -> str:
        self.forced_refreshes += force_refresh
        return f"acc-{self.forced_refreshes + 1}"


class FakeConnections:
    """Stands in for the connection pool: fails with the queued errors first, then answers; records each call's token."""

    def __init__(self, failures: list[ShopHttpError]) -> None:
        self.failures = list(failures)
        self.calls: list[tuple[str, str, dict]] = []
        self.backoffs: list[float] = []

    def back_off(self, shop, user_id, seconds: float) -> None:
        self.backoffs.append(seconds)

    async def get(self, shop, user_id, token):
        # One connection per token, kept between calls like the real pool, so setup memory carries over.
        if getattr(self, "_connection", None) is None or self._connection.token != token:
            self._connection = _FakeConnection(self, token)
        return self._connection


class _FakeConnection:
    def __init__(self, pool: FakeConnections, token: str) -> None:
        self.pool = pool
        self.token = token
        self.applied_setup: str | None = None

    async def call_tool(self, tool, arguments) -> CallToolResult:
        self.pool.calls.append((self.token, tool, arguments))
        if self.pool.failures:
            raise self.pool.failures.pop(0)
        return _result('{"ok": true}')


@pytest.fixture
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr(shop_client.anyio, "sleep", fake_sleep)
    return waits


async def _call(connections: FakeConnections, sessions: FakeSessions | None = None, **kwargs) -> dict:
    return await ShopClient(sessions or FakeSessions(), connections).call(Shop.INSTAMART, _IDENTITY, "get_cart", {}, **kwargs)


async def test_call_uses_the_users_token_and_returns_the_body() -> None:
    connections = FakeConnections([])
    assert await _call(connections) == {"ok": True}
    assert connections.calls == [("acc-1", "get_cart", {})]


async def test_401_refreshes_the_token_once_and_retries() -> None:
    connections, sessions = FakeConnections([ShopHttpError(401)]), FakeSessions()
    assert await _call(connections, sessions) == {"ok": True}
    assert sessions.forced_refreshes == 1
    assert [token for token, _, _ in connections.calls] == ["acc-1", "acc-2"]


async def test_401_twice_asks_the_user_to_log_in_again() -> None:
    with pytest.raises(ShopToolError, match="Run connect_shop to log in again"):
        await _call(FakeConnections([ShopHttpError(401), ShopHttpError(401)]))


async def test_429_waits_as_asked_and_retries(no_sleep) -> None:
    connections = FakeConnections([ShopHttpError(429, retry_after=3.0)])
    assert await _call(connections) == {"ok": True}
    assert no_sleep == [3.0]
    assert len(connections.calls) == 2


async def test_429_with_a_long_wait_returns_a_busy_message_instead(no_sleep) -> None:
    connections = FakeConnections([ShopHttpError(429, retry_after=120.0)])
    with pytest.raises(ShopToolError, match="busy right now. Try again in about 120 seconds"):
        await _call(connections)
    assert (no_sleep, len(connections.calls)) == ([], 1)


async def test_a_dropped_connection_is_retried_once_on_a_fresh_one() -> None:
    connections = FakeConnections([ShopHttpError(None)])
    assert await _call(connections) == {"ok": True}
    assert len(connections.calls) == 2


async def test_a_connection_that_keeps_dropping_says_so() -> None:
    with pytest.raises(ShopToolError, match="Lost the connection to instamart"):
        await _call(FakeConnections([ShopHttpError(None), ShopHttpError(None)]))


async def test_no_retry_when_the_caller_forbids_it(no_sleep) -> None:
    connections, sessions = FakeConnections([ShopHttpError(429, retry_after=1.0)]), FakeSessions()
    with pytest.raises(ShopToolError, match="busy"):
        await _call(connections, sessions, retry=False)
    assert (len(connections.calls), sessions.forced_refreshes, no_sleep) == (1, 0, [])


async def test_other_http_errors_are_not_retried() -> None:
    connections = FakeConnections([ShopHttpError(500)])
    with pytest.raises(ShopToolError, match="failed with HTTP 500"):
        await _call(connections)
    assert len(connections.calls) == 1


async def test_revoked_session_419_asks_for_a_new_login() -> None:
    with pytest.raises(ShopToolError, match="log in again"):
        await _call(FakeConnections([ShopHttpError(419)]))


async def test_giving_up_on_429_starts_a_cool_down(no_sleep) -> None:
    connections = FakeConnections([ShopHttpError(429, retry_after=1.0), ShopHttpError(429, retry_after=1.0)])
    with pytest.raises(ShopToolError, match="busy right now. Try again in about 30 seconds"):
        await _call(connections)
    assert connections.backoffs == [30.0]


async def test_other_errors_do_not_start_a_cool_down() -> None:
    connections = FakeConnections([ShopHttpError(500)])
    with pytest.raises(ShopToolError):
        await _call(connections)
    assert connections.backoffs == []


async def test_setup_calls_run_first_on_the_same_connection() -> None:
    connections = FakeConnections([])
    setup = [("select_saved_address", {"addressId": "a1"})]
    await ShopClient(FakeSessions(), connections).call(Shop.ZEPTO, _IDENTITY, "view_cart", {}, setup=setup)
    assert [tool for _, tool, _ in connections.calls] == ["select_saved_address", "view_cart"]


async def test_a_failed_setup_call_stops_the_tool_call() -> None:
    class FailingSetupConnections(FakeConnections):
        async def get(self, shop, user_id, token):
            class Connection:
                applied_setup = None

                async def call_tool(self, tool, arguments) -> CallToolResult:
                    return _result("unknown address", is_error=True) if tool == "select_saved_address" else _result('{"ok": true}')

            return Connection()

    with pytest.raises(ShopToolError, match="select_saved_address failed: unknown address"):
        await ShopClient(FakeSessions(), FailingSetupConnections([])).call(
            Shop.ZEPTO, _IDENTITY, "view_cart", {}, setup=[("select_saved_address", {"addressId": "bad"})]
        )


async def test_setup_runs_once_per_connection_until_it_changes() -> None:
    connections = FakeConnections([])
    client = ShopClient(FakeSessions(), connections)
    home = [("select_saved_address", {"addressId": "a1"})]
    work = [("select_saved_address", {"addressId": "a2"})]
    await client.call(Shop.ZEPTO, _IDENTITY, "view_cart", {}, setup=home)
    await client.call(Shop.ZEPTO, _IDENTITY, "view_cart", {}, setup=home)
    await client.call(Shop.ZEPTO, _IDENTITY, "view_cart", {}, setup=work)
    assert [tool for _, tool, _ in connections.calls] == [
        "select_saved_address",
        "view_cart",
        "view_cart",
        "select_saved_address",
        "view_cart",
    ]


async def test_call_many_runs_every_call_on_one_session_in_order() -> None:
    connections = FakeConnections([])
    bodies = await ShopClient(FakeSessions(), connections).call_many(
        Shop.INSTAMART, _IDENTITY, [("search_products", {"query": "a"}), ("search_products", {"query": "b"})]
    )
    assert bodies == [{"ok": True}, {"ok": True}]
    assert [arguments["query"] for _, _, arguments in connections.calls] == ["a", "b"]


async def test_a_shop_mcp_error_becomes_a_tool_error_and_is_not_retried() -> None:
    connections = FakeConnections([McpError(ErrorData(code=-32603, message="Internal error"))])
    with pytest.raises(ShopToolError, match="instamart get_cart failed: Internal error"):
        await _call(connections)
    assert len(connections.calls) == 1
