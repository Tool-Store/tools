import pytest

from catalog import Cart, CartItem, ChosenAddress
from constants import ORDER_CODE_TTL_SECONDS, Shop
from order_guard import OrderGuard, cart_fingerprint
from toolstore_client import UserIdentity

HOME = ChosenAddress("home-1", "Home")


def _cart(quantity: int = 1, price: float = 50.0, to_pay: str = "₹50") -> Cart:
    item = CartItem("A", "SKU", "Butter", "100 g", quantity, 66.0, price, True, None)
    return Cart(items=(item,), bill=(), to_pay=to_pay, to_pay_amount=float(to_pay.strip("₹")))


@pytest.fixture
def guard(clock) -> OrderGuard:
    return OrderGuard(clock=clock)


def test_code_works_once_for_the_reviewed_cart(guard, identity) -> None:
    code = guard.issue(Shop.INSTAMART, identity, HOME, _cart())
    guard.redeem(code.lower(), Shop.INSTAMART, identity, HOME, _cart())
    with pytest.raises(ValueError, match="not valid or has expired"):
        guard.redeem(code, Shop.INSTAMART, identity, HOME, _cart())


def test_code_expires(guard, identity, clock) -> None:
    code = guard.issue(Shop.INSTAMART, identity, HOME, _cart())
    clock.now += ORDER_CODE_TTL_SECONDS + 1
    with pytest.raises(ValueError, match="expired"):
        guard.redeem(code, Shop.INSTAMART, identity, HOME, _cart())


def test_code_belongs_to_one_user(guard, identity) -> None:
    code = guard.issue(Shop.INSTAMART, identity, HOME, _cart())
    with pytest.raises(ValueError, match="not valid"):
        guard.redeem(code, Shop.INSTAMART, UserIdentity(jwt="j", user_id="someone-else"), HOME, _cart())


@pytest.mark.parametrize(
    ("address", "cart"),
    [
        (HOME, _cart(quantity=2)),
        (HOME, _cart(price=55.0)),
        (HOME, _cart(to_pay="₹80")),
        (ChosenAddress("work-1", "Work"), _cart()),
    ],
)
def test_any_change_after_the_preview_is_refused(guard, identity, address, cart) -> None:
    code = guard.issue(Shop.INSTAMART, identity, HOME, _cart())
    with pytest.raises(ValueError, match="changed since the preview"):
        guard.redeem(code, Shop.INSTAMART, identity, address, cart)


def test_fingerprint_ignores_item_order() -> None:
    a = CartItem("A", None, "A", "", 1, 1.0, 1.0, True, None)
    b = CartItem("B", None, "B", "", 1, 1.0, 1.0, True, None)
    first = Cart(items=(a, b), bill=(), to_pay="₹2", to_pay_amount=2.0)
    second = Cart(items=(b, a), bill=(), to_pay="₹2", to_pay_amount=2.0)
    assert cart_fingerprint(HOME, first) == cart_fingerprint(HOME, second)
