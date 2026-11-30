import json

import anyio
import httpx
import pytest
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from constants import SHOP_CONNECTION_IDLE_SECONDS, Shop
from shop_connections import ShopConnections, ShopHttpError

pytestmark = pytest.mark.anyio


class ShopGate:
    """ASGI wrapper around a real MCP server: counts handshakes, records tokens, and can refuse requests."""

    def __init__(self, app) -> None:
        self.app = app
        self.initializes = 0
        self.tokens: list[str] = []
        self.refuse_calls: list[tuple[int, dict[str, str]]] = []
        self.refuse_initialize: int | None = None

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope["method"] == "DELETE":
            await self.app(scope, receive, send)
            return
        if scope["method"] == "GET":
            await _respond(send, 405, {})
            return
        body = await _read_body(receive)
        method = json.loads(body).get("method") if body else None
        self.tokens.append(dict(scope["headers"]).get(b"authorization", b"").decode())
        if method == "initialize":
            self.initializes += 1
            if self.refuse_initialize:
                await _respond(send, self.refuse_initialize, {})
                return
        if method == "tools/call" and self.refuse_calls:
            status, headers = self.refuse_calls.pop(0)
            await _respond(send, status, headers)
            return
        await self.app(scope, _replay(body, receive), send)


async def _read_body(receive) -> bytes:
    body, more = b"", True
    while more:
        message = await receive()
        body += message.get("body", b"")
        more = message.get("more_body", False)
    return body


def _replay(body: bytes, receive):
    sent = False

    async def replay():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return await receive()

    return replay


async def _respond(send, status: int, headers: dict[str, str]) -> None:
    await send({"type": "http.response.start", "status": status, "headers": [(k.encode(), v.encode()) for k, v in headers.items()]})
    await send({"type": "http.response.body", "body": b""})


@pytest.fixture
async def gate():
    server = FastMCP(
        "fake-instamart",
        json_response=True,
        streamable_http_path="/im",
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )

    @server.tool()
    def echo(text: str) -> dict:
        return {"echo": text}

    shop_gate = ShopGate(server.streamable_http_app())
    async with server.session_manager.run():
        yield shop_gate


@pytest.fixture
async def pool(gate, clock):
    connections = ShopConnections(transport=httpx.ASGITransport(app=gate), clock=clock)
    yield connections
    await connections.close_all()


async def _echo(pool: ShopConnections, token: str = "acc-1", user_id: str = "user-1") -> str:
    connection = await pool.get(Shop.INSTAMART, user_id, token)
    result = await connection.call_tool("echo", {"text": "hi"})
    return json.loads(result.content[0].text)["echo"]


async def test_one_handshake_serves_many_calls(pool, gate) -> None:
    for _ in range(3):
        assert await _echo(pool) == "hi"
    assert gate.initializes == 1


async def test_each_user_gets_their_own_connection(pool, gate) -> None:
    await _echo(pool, user_id="user-1")
    await _echo(pool, user_id="user-2")
    assert gate.initializes == 2


async def test_a_new_token_opens_a_new_connection_with_that_token(pool, gate) -> None:
    await _echo(pool, token="acc-1")
    await _echo(pool, token="acc-2")
    assert gate.initializes == 2
    assert gate.tokens[-1] == "Bearer acc-2"


async def test_a_refused_call_reports_the_status_and_the_next_get_reconnects(pool, gate) -> None:
    connection = await pool.get(Shop.INSTAMART, "user-1", "acc-1")
    gate.refuse_calls.append((401, {}))
    with pytest.raises(ShopHttpError) as refused:
        await connection.call_tool("echo", {"text": "hi"})
    assert refused.value.status == 401
    assert not connection.alive
    assert await _echo(pool) == "hi"
    assert gate.initializes == 2


async def test_429_carries_the_retry_after_wait(pool, gate) -> None:
    connection = await pool.get(Shop.INSTAMART, "user-1", "acc-1")
    gate.refuse_calls.append((429, {"Retry-After": "3"}))
    with pytest.raises(ShopHttpError) as refused:
        await connection.call_tool("echo", {"text": "hi"})
    assert (refused.value.status, refused.value.retry_after) == (429, 3.0)


async def test_a_refused_handshake_is_reported_and_not_kept(pool, gate) -> None:
    gate.refuse_initialize = 401
    with pytest.raises(ShopHttpError) as refused:
        await pool.get(Shop.INSTAMART, "user-1", "acc-1")
    assert refused.value.status == 401
    gate.refuse_initialize = None
    assert await _echo(pool) == "hi"


async def test_idle_connections_are_closed_and_reopened_on_demand(pool, gate, clock) -> None:
    await _echo(pool)
    clock.now += SHOP_CONNECTION_IDLE_SECONDS + 1
    await _echo(pool)
    assert gate.initializes == 2


async def test_parallel_calls_share_one_handshake(pool, gate) -> None:
    async with anyio.create_task_group() as tasks:
        for _ in range(4):
            tasks.start_soon(_echo, pool)
    assert gate.initializes == 1


async def test_back_off_answers_busy_without_touching_the_shop(pool, gate, clock) -> None:
    pool.back_off(Shop.INSTAMART, "user-1", 30.0)
    with pytest.raises(ShopHttpError) as busy:
        await pool.get(Shop.INSTAMART, "user-1", "acc-1")
    assert (busy.value.status, busy.value.retry_after) == (429, 30.0)
    assert gate.initializes == 0
    clock.now += 31
    assert await _echo(pool) == "hi"


async def test_back_off_is_per_user(pool, gate) -> None:
    pool.back_off(Shop.INSTAMART, "user-1", 30.0)
    assert await _echo(pool, user_id="user-2") == "hi"
