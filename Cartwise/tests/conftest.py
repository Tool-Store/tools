"""Shared fixtures: env settings, a fake Tool Store, and a fake shop login server."""

import json
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shop_client import ShopToolError
from toolstore_client import UserIdentity

TOOLSTORE_HOST = "toolstore.test"
SHOP_HOST = "mcp.swiggy.test"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def cartwise_env(monkeypatch: pytest.MonkeyPatch) -> None:
    values = {
        "TOOLSTORE_API_BASE": f"http://{TOOLSTORE_HOST}/dev_api/v1",
        "TOOLSTORE_DEV_SLUG": "dev",
        "TOOLSTORE_TOOL_SLUG": "cartwise",
        "TOOLSTORE_JWT": "env-jwt",
        "TOOLSTORE_USER_ID": "env-user",
        "CARTWISE_INSTAMART_MCP_URL": f"https://{SHOP_HOST}/im",
        "CARTWISE_ZEPTO_MCP_URL": "https://mcp.zepto.test/mcp",
        "CARTWISE_PUBLIC_BASE_URL": "http://localhost:8000",
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)


@pytest.fixture
def identity() -> UserIdentity:
    return UserIdentity(jwt="jwt-1", user_id="user-1")


class FakeToolStore:
    """In-memory stand-in for the Tool Store user-data endpoints."""

    def __init__(self) -> None:
        self.doc: dict[str, Any] | None = None
        self.status_override: int | None = None
        self.calls: list[str] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request.method)
        if self.status_override:
            return httpx.Response(self.status_override)
        if request.method == "GET":
            return httpx.Response(404) if self.doc is None else httpx.Response(200, json={"data": self.doc})
        if request.method == "PUT" and self.doc is None:
            return httpx.Response(404)
        self.doc = json.loads(request.content)["data"]
        return httpx.Response(200, json={})


class FakeShop:
    """In-memory stand-in for a shop's OAuth discovery, registration, token and logout endpoints."""

    def __init__(self) -> None:
        self.token_status = 200
        self.logout_status = 200
        self.token_forms: list[dict[str, str]] = []
        self.registrations: list[dict[str, Any]] = []
        self.logout_headers: list[str] = []
        self.discovery_calls = 0
        self.next_tokens: dict[str, Any] = {"access_token": "acc-1", "refresh_token": "ref-1", "expires_in": 3600}

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/.well-known/oauth-protected-resource":
            self.discovery_calls += 1
            return httpx.Response(200, json={"authorization_servers": [f"https://{SHOP_HOST}/auth"], "scopes_supported": ["mcp:tools"]})
        if path == "/.well-known/oauth-authorization-server/auth":
            return httpx.Response(200, json=self._server_metadata())
        if path == "/auth/register":
            self.registrations.append(json.loads(request.content))
            return httpx.Response(201, json={"client_id": "client-1"})
        if path == "/auth/token":
            return self._token(request)
        if path == "/auth/logout":
            self.logout_headers.append(request.headers.get("Authorization", ""))
            return httpx.Response(self.logout_status, json={})
        return httpx.Response(404)

    def _token(self, request: httpx.Request) -> httpx.Response:
        self.token_forms.append(dict(httpx.QueryParams(request.content.decode())))
        if self.token_status != 200:
            return httpx.Response(self.token_status, json={"error": "invalid_grant"})
        return httpx.Response(200, json=self.next_tokens)

    @staticmethod
    def _server_metadata() -> dict[str, Any]:
        base = f"https://{SHOP_HOST}/auth"
        return {
            "authorization_endpoint": f"{base}/authorize",
            "token_endpoint": f"{base}/token",
            "registration_endpoint": f"{base}/register",
            "scopes_supported": ["mcp:tools", "mcp:resources"],
        }


@pytest.fixture
def fake_toolstore() -> FakeToolStore:
    return FakeToolStore()


@pytest.fixture
def fake_shop() -> FakeShop:
    return FakeShop()


@pytest.fixture
def http(fake_toolstore: FakeToolStore, fake_shop: FakeShop) -> httpx.AsyncClient:
    def dispatch(request: httpx.Request) -> httpx.Response:
        if request.url.host == TOOLSTORE_HOST:
            return fake_toolstore.handle(request)
        if request.url.host == SHOP_HOST:
            return fake_shop.handle(request)
        return httpx.Response(599)

    return httpx.AsyncClient(transport=httpx.MockTransport(dispatch))


class Clock:
    """Controllable time source for expiry tests."""

    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


class FakeCartShop:
    """Keeps an Instamart-shaped cart in memory and applies update_cart / clear_cart like Swiggy does."""

    def __init__(self) -> None:
        self.items: list[dict] = []
        self.shop_max: dict[str, int] = {}
        self.drop: set[str] = set()
        self.checkout_error: str | None = None
        self.retry_flags: dict[str, bool] = {}
        self.setups: list[list] = []
        self.calls: list[tuple[str, dict]] = []

    def put(self, spin_id: str, quantity: int, max_quantity: int | None = None) -> None:
        self.items.append(self._item(spin_id, f"cart-sku-{spin_id}", quantity, max_quantity))

    async def call(self, shop, identity, tool, arguments, setup=(), retry: bool = True) -> dict:
        self.calls.append((tool, arguments))
        self.setups.append(list(setup))
        self.retry_flags[tool] = retry
        if tool == "update_cart":
            self.items = [
                self._item(line["spinId"], line.get("skuId"), min(line["quantity"], self.shop_max.get(line["spinId"], 99)), None)
                for line in arguments["items"]
                if line["spinId"] not in self.drop
            ]
        elif tool == "clear_cart":
            self.items = []
            return {"success": True}
        elif tool == "checkout":
            if self.checkout_error:
                raise ShopToolError(self.checkout_error)
            return {"message": "Instamart order placed successfully", "orderId": "ORDER-1"}
        elif tool == "get_orders":
            return {"orders": [], "hasMore": False}
        return self._body()

    def _body(self) -> dict:
        item_total = sum(item["discountedFinalPrice"] * item["quantity"] for item in self.items)
        return {
            "items": self.items,
            "billBreakdown": {"lineItems": [{"label": "Item Total", "value": f"₹{item_total}"}], "toPay": {"value": f"₹{item_total}"}},
        }

    @staticmethod
    def _item(spin_id: str, sku_id: str | None, quantity: int, max_quantity: int | None) -> dict:
        return {
            "spinId": spin_id,
            "skuId": sku_id,
            "itemName": f"Item {spin_id}",
            "quantity": quantity,
            "mrp": 50,
            "discountedFinalPrice": 50,
            "isInStockAndAvailable": True,
            "maxQuantity": max_quantity,
        }


@pytest.fixture
def cart_shop() -> FakeCartShop:
    return FakeCartShop()


@pytest.fixture
def home_address_chosen(fake_toolstore: FakeToolStore) -> None:
    fake_toolstore.doc = {
        "delivery_addresses": {"instamart": {"id": "home-1", "label": "Home"}, "zepto": {"id": "z-addr", "label": "Other"}}
    }


class FakeZeptoShop:
    """Zepto-shaped fake: a per-session selected address, an upsert cart keyed by device, preview vs confirmed orders."""

    def __init__(self) -> None:
        self.items: dict[str, dict] = {}
        self.calls: list[tuple[str, dict]] = []
        self.setups: list[list] = []
        self.orders: list[dict] = []
        self.preview_error: str | None = None

    def put(self, variant_id: str, quantity: int, price_paise: int = 5000) -> None:
        self.items[variant_id] = {
            "productVariantId": variant_id,
            "storeProductId": f"sp-{variant_id}",
            "name": f"Item {variant_id}",
            "quantity": quantity,
            "price": price_paise,
            "mrp": price_paise,
            "availableQuantity": 5,
        }

    async def call(self, shop, identity, tool, arguments, setup=(), retry: bool = True) -> dict:
        self.calls.append((tool, arguments))
        self.setups.append(list(setup))
        if tool == "update_cart":
            for line in arguments["cartItems"]:
                if line["quantity"] == 0:
                    self.items.pop(line["productVariantId"], None)
                else:
                    self.put(line["productVariantId"], line["quantity"])
            return {"items": list(self.items.values())}
        if tool == "create_order":
            return self._order(arguments)
        return {"items": list(self.items.values()), "isEmpty": not self.items}

    def _order(self, arguments: dict) -> dict:
        subtotal = sum(item["price"] * item["quantity"] for item in self.items.values())
        if arguments.get("confirmOrder") is not True and self.preview_error:
            raise ShopToolError(self.preview_error)
        if arguments.get("confirmOrder") is True:
            self.orders.append(arguments)
            return {"message": "Order placed on Zepto", "orderId": "Z-1"}
        items = [{k: item[k] for k in ("name", "price", "productVariantId", "storeProductId", "quantity")} for item in self.items.values()]
        return {
            "isPreview": True,
            "items": items,
            "toPay": f"₹{(subtotal + 3900) // 100}",
            "toPayAmount": subtotal + 3900,
            "deliverable": True,
            "subTotal": subtotal,
            "deliveryFee": 3000,
            "packagingFee": 900,
        }


@pytest.fixture
def zepto_shop() -> FakeZeptoShop:
    return FakeZeptoShop()
