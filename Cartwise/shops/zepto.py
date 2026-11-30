"""Zepto: its MCP tool names and how its responses map to Cartwise shapes."""

from typing import Any

from catalog import Address, BillLine, Cart, CartItem, CartLine, Product, SearchResult, ToolCall, Variant

MCP_URL_ENV = "CARTWISE_ZEPTO_MCP_URL"
# Zepto lists a standard revocation endpoint in its OAuth metadata, so no custom logout path is needed.
LOGOUT_PATH = None

ADDRESSES_TOOL = "list_saved_addresses"
CART_TOOL = "view_cart"
CHECKOUT_TOOL = "create_order"
ORDERS_TOOL = "list_order_history"
ORDERS_PAGE_SIZE = 10
ORDERS_WINDOW = "recent orders"
CANCEL_HELP = "To cancel, open the order in the Zepto app and use its help or cancel option."
_SELECT_ADDRESS_TOOL = "select_saved_address"
_UPDATE_CART_TOOL = "update_cart"
_SEARCH_MANY_TOOL = "search_multiple_products"
_FEES_NOTE = "Delivery and other fees are added in preview_order."


def addresses_args(_page: int) -> dict[str, Any]:
    """Zepto returns every saved address in one reply."""
    return {}


def parse_addresses(body: dict[str, Any]) -> tuple[list[Address], bool]:
    addresses = [
        Address(id=item["id"], label=item.get("label") or "Saved address", line=item.get("addressLine", ""))
        for item in body.get("addresses") or []
    ]
    return addresses, False


def session_setup(address_id: str) -> list[ToolCall]:
    """Zepto keeps the address and store per session, so each session selects it before shopping."""
    return [(_SELECT_ADDRESS_TOOL, {"addressId": address_id})]


def search_calls(_address_id: str, queries: list[str]) -> list[ToolCall]:
    """Zepto searches many products in one call."""
    return [(_SEARCH_MANY_TOOL, {"queries": list(queries)})]


def parse_searches(queries: list[str], bodies: list[dict[str, Any]]) -> list[SearchResult]:
    """One result per query, matched to Zepto's sections by query text; a query with no section found nothing."""
    sections = {_normalised(section.get("query")): section for section in bodies[0].get("sections") or []}
    return [
        SearchResult(tuple(_product(item) for item in (sections.get(_normalised(query)) or {}).get("products") or []), ())
        for query in queries
    ]


def cart_update(_address_id: str, device_key: str, keep: list[CartLine], removed: list[CartLine]) -> ToolCall:
    """Zepto updates only the items sent (quantity 0 removes one) and files the cart under a per-user device key."""
    items = [_cart_item_arg(line, line.quantity) for line in keep] + [_cart_item_arg(line, 0) for line in removed]
    return _UPDATE_CART_TOOL, {"deviceId": device_key, "cartItems": items}


def parse_cart(body: dict[str, Any]) -> Cart:
    items = tuple(_cart_item(item) for item in body.get("items") or [])
    item_total = sum(item.price * item.quantity for item in items)
    return Cart(
        items=items,
        bill=(BillLine("Item total", _rupee_text(item_total), _FEES_NOTE),),
        to_pay=_rupee_text(item_total),
        to_pay_amount=item_total,
    )


def parse_cart_reply(_tool: str, _body: dict[str, Any]) -> Cart | None:
    """update_cart only echoes the ids and quantities sent, so the caller reads the cart for names and prices."""
    return None


def preview_call(address_id: str) -> ToolCall | None:
    """Zepto's own bill: create_order with confirmOrder false only previews and never places the order."""
    return CHECKOUT_TOOL, {"confirmOrder": False, "userAddressId": address_id}


def parse_preview(body: dict[str, Any]) -> Cart:
    if body.get("isPreview") is not True:
        raise ValueError("Zepto did not return an order preview, so nothing can be shown or confirmed. Check the Zepto app.")
    deliverable = bool(body.get("deliverable"))
    items = tuple(_preview_item(item, deliverable) for item in body.get("items") or [])
    return Cart(items=items, bill=_preview_bill(body), to_pay=str(body.get("toPay") or ""), to_pay_amount=_paise(body.get("toPayAmount")))


def checkout_args(address_id: str) -> dict[str, Any]:
    # Cash on Delivery only: create_order is Zepto's COD order tool.
    return {"confirmOrder": True, "userAddressId": address_id}


def checkout_message(body: dict[str, Any]) -> str | None:
    return body.get("message") or body.get("summary")


def orders_args(_active_only: bool, cursor: str | None) -> dict[str, Any]:
    """Zepto pages by number; the cursor is the page to fetch. It has no active-only filter."""
    if cursor is not None and not cursor.isdigit():
        raise ValueError("For Zepto, cursor is a page number such as '2'.")
    return {"limit": ORDERS_PAGE_SIZE, "pageNumber": int(cursor) if cursor else 1}


def _cart_item_arg(line: CartLine, quantity: int) -> dict[str, Any]:
    if not line.sku_id:
        raise ValueError("Zepto needs the variant's sku_id from search_products to change the cart.")
    return {"productVariantId": line.item_id, "storeProductId": line.sku_id, "quantity": quantity}


def _product(item: dict[str, Any]) -> Product:
    available = item.get("availableQuantity")
    variant = Variant(
        item_id=item["productVariantId"],
        sku_id=item.get("storeProductId"),
        size=item.get("packSize") or "",
        mrp=_paise(item.get("mrp")),
        price=_paise(item.get("price")),
        unit_price="",
        in_stock=bool(available),
        max_quantity=available,
    )
    return Product(product_id=item["productVariantId"], name=item.get("name", ""), brand="", variants=(variant,))


def _cart_item(item: dict[str, Any]) -> CartItem:
    available = item.get("availableQuantity")
    return CartItem(
        item_id=item["productVariantId"],
        sku_id=item.get("storeProductId"),
        name=item.get("name", ""),
        size=item.get("packSize") or "",
        quantity=int(item.get("quantity") or 0),
        mrp=_paise(item.get("mrp")),
        price=_paise(item.get("price")),
        in_stock=bool(available),
        max_quantity=available,
    )


def _preview_item(item: dict[str, Any], deliverable: bool) -> CartItem:
    price = _paise(item.get("price"))
    return CartItem(
        item_id=item["productVariantId"],
        sku_id=item.get("storeProductId"),
        name=item.get("name", ""),
        size="",
        quantity=int(item.get("quantity") or 0),
        mrp=price,
        price=price,
        in_stock=deliverable,
        max_quantity=None,
    )


def _preview_bill(body: dict[str, Any]) -> tuple[BillLine, ...]:
    lines = [
        BillLine("Item total", _rupee_text(_paise(body.get("subTotal"))), None),
        BillLine("Delivery fee", _rupee_text(_paise(body.get("deliveryFee"))), body.get("deliveryFeeMessage")),
        BillLine("Packaging fee", _rupee_text(_paise(body.get("packagingFee"))), None),
    ]
    if body.get("taxes"):
        lines.append(BillLine("Taxes", _rupee_text(_paise(body["taxes"])), None))
    if body.get("discount"):
        lines.append(BillLine("Discount", "-" + _rupee_text(_paise(body["discount"])), None))
    return tuple(lines)


def _normalised(query: Any) -> str:
    return " ".join(str(query or "").lower().split())


def _paise(value: Any) -> float:
    """Zepto sends money in paise: 6600 -> 66.0"""
    return float(value or 0) / 100


def _rupee_text(rupees: float) -> str:
    return f"₹{rupees:,.2f}".replace(".00", "")
