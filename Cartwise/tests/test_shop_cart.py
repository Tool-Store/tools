import pytest

from catalog import CartLine
from constants import MAX_ITEM_QUANTITY, Shop
from shop_cart import ShopCart, device_key
from toolstore_client import UserIdentity

pytestmark = pytest.mark.anyio


@pytest.fixture
def cart(cart_shop, http, home_address_chosen) -> ShopCart:
    return ShopCart(cart_shop, http)


def _quantities(view: dict) -> dict[str, int]:
    return {item["item_id"]: item["quantity"] for item in view["items"]}


async def test_cart_needs_a_delivery_address(cart_shop, http, identity) -> None:
    with pytest.raises(RuntimeError, match="set_delivery_address"):
        await ShopCart(cart_shop, http).view(Shop.INSTAMART, identity)


async def test_view_shows_items_bill_and_address(cart, cart_shop, identity) -> None:
    cart_shop.put("A", 2)
    view = await cart.view(Shop.INSTAMART, identity)
    assert view["delivering_to"] == "Home"
    assert _quantities(view) == {"A": 2}
    assert (view["to_pay"], view["to_pay_amount"]) == ("₹100", 100.0)


async def test_adding_keeps_every_item_already_in_the_cart(cart, cart_shop, identity) -> None:
    cart_shop.put("A", 2)
    cart_shop.put("B", 1)
    view = await cart.add(Shop.INSTAMART, identity, [CartLine("C", "sku-C", 1)])
    assert _quantities(view) == {"A": 2, "B": 1, "C": 1}
    sent = next(arguments for tool, arguments in cart_shop.calls if tool == "update_cart")
    assert sent["selectedAddressId"] == "home-1"
    assert {"spinId": "A", "skuId": "cart-sku-A", "quantity": 2} in sent["items"]


async def test_adding_an_item_already_in_the_cart_raises_its_quantity(cart, cart_shop, identity) -> None:
    cart_shop.put("A", 2)
    view = await cart.add(Shop.INSTAMART, identity, [CartLine("A", None, 3)])
    assert _quantities(view) == {"A": 5}


async def test_adding_past_the_shop_limit_is_refused_before_calling_the_shop(cart, cart_shop, identity) -> None:
    cart_shop.put("A", 1, max_quantity=1)
    with pytest.raises(ValueError, match="Only 1 of Item A are allowed per order; that would make 2"):
        await cart.add(Shop.INSTAMART, identity, [CartLine("A", None, 1)])
    assert [tool for tool, _ in cart_shop.calls] == ["get_cart"]


@pytest.mark.parametrize("quantity", [0, -1, MAX_ITEM_QUANTITY + 1])
async def test_quantity_must_be_within_limits(cart, identity, quantity) -> None:
    with pytest.raises(ValueError, match="between 1 and"):
        await cart.add(Shop.INSTAMART, identity, [CartLine("A", None, quantity)])


async def test_shop_capping_a_new_item_is_reported(cart, cart_shop, identity) -> None:
    cart_shop.shop_max["A"] = 1
    view = await cart.add(Shop.INSTAMART, identity, [CartLine("A", None, 3)])
    assert view["notes"] == ["instamart only allowed 1 of Item A (asked for 3)."]


async def test_shop_dropping_an_item_is_reported(cart, cart_shop, identity) -> None:
    cart_shop.put("B", 1)
    cart_shop.drop.add("A")
    view = await cart.add(Shop.INSTAMART, identity, [CartLine("A", None, 1)])
    assert "did not add item A" in view["notes"][0]
    assert _quantities(view) == {"B": 1}


async def test_removing_keeps_the_other_items(cart, cart_shop, identity) -> None:
    cart_shop.put("A", 1)
    cart_shop.put("B", 2)
    view = await cart.remove(Shop.INSTAMART, identity, "A")
    assert _quantities(view) == {"B": 2}


async def test_removing_the_last_item_clears_the_cart(cart, cart_shop, identity) -> None:
    cart_shop.put("A", 1)
    view = await cart.remove(Shop.INSTAMART, identity, "A")
    assert view["items"] == []
    assert "clear_cart" in [tool for tool, _ in cart_shop.calls]
    assert "update_cart" not in [tool for tool, _ in cart_shop.calls]


async def test_removing_an_item_not_in_the_cart_is_refused(cart, cart_shop, identity) -> None:
    with pytest.raises(ValueError, match="not in the instamart cart"):
        await cart.remove(Shop.INSTAMART, identity, "missing")


def test_device_key_is_stable_per_user_and_hides_the_user_id() -> None:
    key = device_key(UserIdentity(jwt="j", user_id="user-1"))
    assert key == device_key(UserIdentity(jwt="other", user_id="user-1"))
    assert key != device_key(UserIdentity(jwt="j", user_id="user-2"))
    assert key.startswith("cartwise-")
    assert "user-1" not in key


async def test_instamart_calls_need_no_session_setup(cart, cart_shop, identity) -> None:
    await cart.view(Shop.INSTAMART, identity)
    assert cart_shop.setups == [[]]


async def test_zepto_selects_the_address_before_every_cart_call(zepto_shop, http, identity, home_address_chosen) -> None:
    await ShopCart(zepto_shop, http).add(Shop.ZEPTO, identity, [CartLine("PV1", "sp-PV1", 1)])
    assert zepto_shop.setups
    assert all(setup == [("select_saved_address", {"addressId": "z-addr"})] for setup in zepto_shop.setups)


async def test_zepto_add_sends_the_device_key_and_keeps_other_items(zepto_shop, http, identity, home_address_chosen) -> None:
    zepto_shop.put("PV0", 2)
    view = await ShopCart(zepto_shop, http).add(Shop.ZEPTO, identity, [CartLine("PV1", "sp-PV1", 1)])
    sent = next(arguments for tool, arguments in zepto_shop.calls if tool == "update_cart")
    assert sent["deviceId"] == device_key(identity)
    assert _quantities(view) == {"PV0": 2, "PV1": 1}


async def test_zepto_remove_sends_quantity_zero(zepto_shop, http, identity, home_address_chosen) -> None:
    zepto_shop.put("PV0", 2)
    zepto_shop.put("PV1", 1)
    view = await ShopCart(zepto_shop, http).remove(Shop.ZEPTO, identity, "PV1")
    sent = next(arguments for tool, arguments in zepto_shop.calls if tool == "update_cart")
    assert {"productVariantId": "PV1", "storeProductId": "sp-PV1", "quantity": 0} in sent["cartItems"]
    assert _quantities(view) == {"PV0": 2}


async def test_bulk_add_uses_one_cart_update_for_many_items(cart, cart_shop, identity) -> None:
    cart_shop.put("A", 1)
    additions = [CartLine("B", "sku-B", 2), CartLine("C", "sku-C", 1), CartLine("A", None, 1)]
    view = await cart.add(Shop.INSTAMART, identity, additions)
    assert _quantities(view) == {"A": 2, "B": 2, "C": 1}
    assert [tool for tool, _ in cart_shop.calls] == ["get_cart", "update_cart"]


async def test_repeated_items_in_one_bulk_add_are_summed(cart, cart_shop, identity) -> None:
    view = await cart.add(Shop.INSTAMART, identity, [CartLine("B", "sku-B", 1), CartLine("B", "sku-B", 2)])
    assert _quantities(view) == {"B": 3}


async def test_bulk_add_refuses_more_than_the_maximum(cart, identity) -> None:
    with pytest.raises(ValueError, match="at most 15"):
        await cart.add(Shop.INSTAMART, identity, [CartLine(f"I{n}", None, 1) for n in range(16)])


async def test_one_item_over_its_limit_stops_the_whole_bulk_add(cart, cart_shop, identity) -> None:
    cart_shop.put("A", 1, max_quantity=1)
    with pytest.raises(ValueError, match="Only 1 of Item A"):
        await cart.add(Shop.INSTAMART, identity, [CartLine("B", "sku-B", 1), CartLine("A", None, 1)])
    assert [tool for tool, _ in cart_shop.calls] == ["get_cart"]
