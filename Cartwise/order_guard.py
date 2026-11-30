"""Single-use confirmation codes that tie an order to the exact cart, total and address the user reviewed."""

import hashlib
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass

from catalog import Cart, ChosenAddress
from constants import ORDER_CODE_TTL_SECONDS, Shop
from toolstore_client import UserIdentity


@dataclass(frozen=True)
class PendingOrder:
    shop: Shop
    user_id: str
    fingerprint: str
    created_at: float


def cart_fingerprint(address: ChosenAddress, cart: Cart) -> str:
    """Changes whenever an item, quantity, price, the total or the address changes."""
    lines = sorted(f"{item.item_id}:{item.quantity}:{item.price}" for item in cart.items)
    raw = "|".join([address.id, cart.to_pay, *lines])
    return hashlib.sha256(raw.encode()).hexdigest()


class OrderGuard:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        # In memory on purpose: a code only lives for a few minutes.
        self._pending: dict[str, PendingOrder] = {}

    def issue(self, shop: Shop, identity: UserIdentity, address: ChosenAddress, cart: Cart) -> str:
        self._drop_expired()
        code = secrets.token_hex(3).upper()
        self._pending[code] = PendingOrder(shop, identity.user_id, cart_fingerprint(address, cart), self._clock())
        return code

    def redeem(self, code: str, shop: Shop, identity: UserIdentity, address: ChosenAddress, cart: Cart) -> None:
        """Use up a code; refuse if it is unknown, expired, someone else's, or the cart changed since the preview."""
        self._drop_expired()
        pending = self._pending.pop(code.strip().upper(), None)
        if pending is None or pending.shop != shop or pending.user_id != identity.user_id:
            raise ValueError("This confirmation code is not valid or has expired. Run preview_order again.")
        if pending.fingerprint != cart_fingerprint(address, cart):
            raise ValueError("The cart, total or address changed since the preview. Run preview_order again and show the new bill.")

    def _drop_expired(self) -> None:
        cutoff = self._clock() - ORDER_CODE_TTL_SECONDS
        for code in [c for c, pending in self._pending.items() if pending.created_at < cutoff]:
            del self._pending[code]
