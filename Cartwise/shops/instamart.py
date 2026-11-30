"""Swiggy Instamart: its MCP tool names and how its responses map to Cartwise shapes."""

import re
from typing import Any

from catalog import Address, BillLine, Cart, CartItem, CartLine, Product, SearchResult, ToolCall, Variant

MCP_URL_ENV = "CARTWISE_INSTAMART_MCP_URL"
# Swiggy revokes sessions here; it is not listed in its OAuth metadata.
LOGOUT_PATH = "/auth/logout"

ADDRESSES_TOOL = "get_addresses"
_SEARCH_TOOL = "search_products"
CART_TOOL = "get_cart"
_UPDATE_CART_TOOL = "update_cart"
# update_cart needs at least one item, so emptying the cart goes through clear_cart.
_CLEAR_CART_TOOL = "clear_cart"
CHECKOUT_TOOL = "checkout"
ORDERS_TOOL = "get_orders"
ORDERS_PAGE_SIZE = 10
ORDERS_WINDOW = "last 15 days"
CANCEL_HELP = "To cancel your order, please call Swiggy customer care at 080-67466729."


def addresses_args(page: int) -> dict[str, Any]:
    return {"page": page}


def parse_addresses(body: dict[str, Any]) -> tuple[list[Address], bool]:
    """Addresses on this page, and whether more pages exist."""
    addresses = [
        Address(
            id=item["id"], label=item.get("addressTag") or item.get("addressCategory") or "Saved address", line=item.get("addressLine", "")
        )
        for item in body.get("addresses") or []
    ]
    return addresses, bool((body.get("pagination") or {}).get("hasMore"))


def session_setup(_address_id: str) -> list[ToolCall]:
    """Swiggy takes the address on every call, so a session needs no setup."""
    return []


def search_calls(address_id: str, queries: list[str]) -> list[ToolCall]:
    """Swiggy searches one product per call, so a bulk search is one call per query."""
    return [(_SEARCH_TOOL, {"addressId": address_id, "query": query}) for query in queries]


def parse_searches(_queries: list[str], bodies: list[dict[str, Any]]) -> list[SearchResult]:
    return [_parse_search(body) for body in bodies]


def _parse_search(body: dict[str, Any]) -> SearchResult:
    return SearchResult(
        products=tuple(_product(item) for item in body.get("products") or []),
        similar_products=tuple(_product(item) for item in body.get("similarProducts") or []),
    )


def cart_update(address_id: str, _device_key: str, keep: list[CartLine], _removed: list[CartLine]) -> ToolCall:
    """Swiggy replaces the whole cart with the list sent, so it must hold every item to keep."""
    if not keep:
        return _CLEAR_CART_TOOL, {}
    items = [{"spinId": line.item_id, "quantity": line.quantity} | ({"skuId": line.sku_id} if line.sku_id else {}) for line in keep]
    return _UPDATE_CART_TOOL, {"selectedAddressId": address_id, "items": items}


def parse_cart_reply(tool: str, body: dict[str, Any]) -> Cart | None:
    """update_cart answers with the full cart; clear_cart doesn't, so then the caller reads the cart again."""
    return None if tool == _CLEAR_CART_TOOL else parse_cart(body)


def preview_call(_address_id: str) -> ToolCall | None:
    """get_cart already carries the full bill, so no separate preview call is needed."""
    return None


def checkout_args(address_id: str) -> dict[str, Any]:
    # Cash on Delivery only; Swiggy rejects checkout without an explicit payment method.
    return {"addressId": address_id, "paymentMethod": "Cash"}


def checkout_message(body: dict[str, Any]) -> str | None:
    """Swiggy asks for its own success message to be shown word for word."""
    return body.get("message")


def orders_args(active_only: bool, cursor: str | None) -> dict[str, Any]:
    return {"count": ORDERS_PAGE_SIZE, "activeOnly": active_only} | ({"cursor": cursor} if cursor else {})


def parse_cart(body: dict[str, Any]) -> Cart:
    breakdown = body.get("billBreakdown") or {}
    to_pay = str((breakdown.get("toPay") or {}).get("value") or body.get("cartTotalAmount") or "₹0")
    return Cart(
        items=tuple(_cart_item(item) for item in body.get("items") or []),
        bill=tuple(
            BillLine(line.get("label", ""), str(line.get("value", "")), line.get("note")) for line in breakdown.get("lineItems") or []
        ),
        to_pay=to_pay,
        to_pay_amount=_rupees(to_pay),
    )


def _cart_item(item: dict[str, Any]) -> CartItem:
    return CartItem(
        item_id=item["spinId"],
        sku_id=item.get("skuId"),
        name=item.get("itemName", ""),
        size=item.get("itemVariant", ""),
        quantity=int(item.get("quantity") or 0),
        mrp=float(item.get("mrp") or 0),
        price=float(item.get("discountedFinalPrice") or item.get("mrp") or 0),
        in_stock=bool(item.get("isInStockAndAvailable")),
        max_quantity=item.get("maxQuantity"),
    )


def _rupees(text: str) -> float:
    """'₹1,234.50' -> 1234.5"""
    digits = re.sub(r"[^\d.]", "", text)
    if not digits:
        raise ValueError(f"Could not read the amount '{text}' from Instamart.")
    return float(digits)


def _product(item: dict[str, Any]) -> Product:
    return Product(
        product_id=item["productId"],
        name=item.get("displayName", ""),
        brand=item.get("brand", ""),
        variants=tuple(_variant(variation) for variation in item.get("variations") or []),
    )


def _variant(variation: dict[str, Any]) -> Variant:
    price = variation.get("price") or {}
    return Variant(
        item_id=variation["spinId"],
        sku_id=variation.get("skuId"),
        size=variation.get("quantityDescription", ""),
        mrp=float(price.get("mrp") or 0),
        price=float(price.get("offerPrice") or price.get("mrp") or 0),
        unit_price=price.get("unitLevelPrice", ""),
        in_stock=bool(variation.get("isInStockAndAvailable")),
        max_quantity=variation.get("maxQuantity"),
    )
