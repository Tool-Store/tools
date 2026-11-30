import pytest

from constants import Shop
from order_guard import OrderGuard
from shop_cart import ShopCart
from shop_client import ShopToolError
from shop_orders import ShopOrders

pytestmark = pytest.mark.anyio


@pytest.fixture
def orders(cart_shop, http, clock, home_address_chosen) -> ShopOrders:
    return ShopOrders(cart_shop, ShopCart(cart_shop, http), OrderGuard(clock=clock), http)


def _checkouts(cart_shop) -> list[dict]:
    return [arguments for tool, arguments in cart_shop.calls if tool == "checkout"]


async def test_preview_shows_the_bill_payment_and_a_code(orders, cart_shop, identity) -> None:
    cart_shop.put("A", 2)
    preview = await orders.preview(Shop.INSTAMART, identity)
    assert preview["payment"] == "Cash on Delivery"
    assert preview["delivering_to"] == "Home"
    assert preview["to_pay"] == "₹100"
    assert preview["confirmation_code"]
    assert _checkouts(cart_shop) == []


async def test_empty_cart_cannot_be_previewed(orders, identity) -> None:
    with pytest.raises(ValueError, match="cart is empty"):
        await orders.preview(Shop.INSTAMART, identity)


async def test_place_sends_cash_on_delivery_and_returns_the_shop_message(orders, cart_shop, identity) -> None:
    cart_shop.put("A", 1)
    code = (await orders.preview(Shop.INSTAMART, identity))["confirmation_code"]
    result = await orders.place(Shop.INSTAMART, identity, code)
    assert _checkouts(cart_shop) == [{"addressId": "home-1", "paymentMethod": "Cash"}]
    assert cart_shop.retry_flags["checkout"] is False
    assert result["message"] == "Instamart order placed successfully"
    assert "080-67466729" in result["cancel_help"]


async def test_place_without_a_real_code_never_reaches_the_shop(orders, cart_shop, identity) -> None:
    cart_shop.put("A", 1)
    with pytest.raises(ValueError, match="not valid"):
        await orders.place(Shop.INSTAMART, identity, "ABC123")
    assert _checkouts(cart_shop) == []


async def test_cart_changed_after_preview_is_refused(orders, cart_shop, identity) -> None:
    cart_shop.put("A", 1)
    code = (await orders.preview(Shop.INSTAMART, identity))["confirmation_code"]
    cart_shop.put("B", 1)
    with pytest.raises(ValueError, match="changed since the preview"):
        await orders.place(Shop.INSTAMART, identity, code)
    assert _checkouts(cart_shop) == []


async def test_a_code_places_at_most_one_order(orders, cart_shop, identity) -> None:
    cart_shop.put("A", 1)
    code = (await orders.preview(Shop.INSTAMART, identity))["confirmation_code"]
    await orders.place(Shop.INSTAMART, identity, code)
    with pytest.raises(ValueError, match="not valid"):
        await orders.place(Shop.INSTAMART, identity, code)
    assert len(_checkouts(cart_shop)) == 1


async def test_out_of_stock_items_block_the_preview(orders, cart_shop, identity) -> None:
    cart_shop.put("A", 1)
    cart_shop.items[0]["isInStockAndAvailable"] = False
    preview = await orders.preview(Shop.INSTAMART, identity)
    assert "confirmation_code" not in preview
    assert "out of stock" in preview["notes"][0]


async def test_no_order_limit_by_default(orders, cart_shop, identity) -> None:
    cart_shop.put("A", 999)
    assert "confirmation_code" in await orders.preview(Shop.INSTAMART, identity)


async def test_users_own_limit_blocks_bigger_orders(orders, cart_shop, identity, fake_toolstore) -> None:
    fake_toolstore.doc["max_order_value"] = 80
    cart_shop.put("A", 2)
    preview = await orders.preview(Shop.INSTAMART, identity)
    assert "confirmation_code" not in preview
    assert "above your limit of ₹80" in preview["notes"][0]


async def test_limit_set_after_preview_still_blocks_the_order(orders, cart_shop, identity, fake_toolstore) -> None:
    cart_shop.put("A", 2)
    code = (await orders.preview(Shop.INSTAMART, identity))["confirmation_code"]
    fake_toolstore.doc["max_order_value"] = 80
    with pytest.raises(ValueError, match="above your limit"):
        await orders.place(Shop.INSTAMART, identity, code)
    assert _checkouts(cart_shop) == []


async def test_order_history_is_passed_through_untouched(orders, cart_shop, identity) -> None:
    result = await orders.history(Shop.INSTAMART, identity, active_only=True, cursor="next-1")
    assert cart_shop.calls[-1] == ("get_orders", {"count": 10, "activeOnly": True, "cursor": "next-1"})
    assert result["window"] == "last 15 days"
    assert result["result"] == {"orders": [], "hasMore": False}


async def test_failed_checkout_warns_against_retrying(orders, cart_shop, identity) -> None:
    cart_shop.put("A", 1)
    cart_shop.checkout_error = "instamart checkout failed: timeout"
    code = (await orders.preview(Shop.INSTAMART, identity))["confirmation_code"]
    with pytest.raises(ShopToolError, match="may or may not have gone through"):
        await orders.place(Shop.INSTAMART, identity, code)


@pytest.fixture
def zepto_orders(zepto_shop, http, clock, home_address_chosen) -> ShopOrders:
    return ShopOrders(zepto_shop, ShopCart(zepto_shop, http), OrderGuard(clock=clock), http)


def _zepto_orders_sent(zepto_shop) -> list[dict]:
    return [arguments for tool, arguments in zepto_shop.calls if tool == "create_order"]


async def test_zepto_preview_uses_its_own_bill_and_never_confirms(zepto_orders, zepto_shop, identity) -> None:
    zepto_shop.put("PV1", 1, price_paise=6600)
    preview = await zepto_orders.preview(Shop.ZEPTO, identity)
    assert preview["to_pay"] == "₹105"
    assert [line["label"] for line in preview["bill"]] == ["Item total", "Delivery fee", "Packaging fee"]
    assert all(sent["confirmOrder"] is False for sent in _zepto_orders_sent(zepto_shop))
    assert zepto_shop.orders == []


async def test_zepto_place_confirms_once_after_a_matching_preview(zepto_orders, zepto_shop, identity) -> None:
    zepto_shop.put("PV1", 1, price_paise=6600)
    code = (await zepto_orders.preview(Shop.ZEPTO, identity))["confirmation_code"]
    result = await zepto_orders.place(Shop.ZEPTO, identity, code)
    assert zepto_shop.orders == [{"confirmOrder": True, "userAddressId": "z-addr"}]
    assert result["message"] == "Order placed on Zepto"


async def test_zepto_cart_changed_after_preview_is_refused(zepto_orders, zepto_shop, identity) -> None:
    zepto_shop.put("PV1", 1)
    code = (await zepto_orders.preview(Shop.ZEPTO, identity))["confirmation_code"]
    zepto_shop.put("PV2", 1)
    with pytest.raises(ValueError, match="changed since the preview"):
        await zepto_orders.place(Shop.ZEPTO, identity, code)
    assert zepto_shop.orders == []


async def test_zepto_preview_refusal_explains_what_to_try(zepto_orders, zepto_shop, identity) -> None:
    zepto_shop.put("PV1", 1)
    zepto_shop.preview_error = "zepto create_order failed: Error: Cart is not deliverable: Unknown reason"
    with pytest.raises(ShopToolError, match="not deliverable.*could not prepare this order for Other.*removing the last item"):
        await zepto_orders.preview(Shop.ZEPTO, identity)
    assert zepto_shop.orders == []
