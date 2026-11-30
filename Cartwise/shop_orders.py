"""Ordering in two steps: preview the bill and get a code, then place the order with that code."""

import logging
from typing import Any

import httpx

from catalog import Cart, ChosenAddress
from constants import CASH_ON_DELIVERY, ORDER_CODE_TTL_SECONDS, Shop
from order_guard import OrderGuard
from settings_store import SettingsStore
from shop_cart import ShopCart, cart_view
from shop_client import ShopClient, ShopToolError
from shops import adapter_for
from toolstore_client import ToolStoreClient, UserIdentity

logger = logging.getLogger(__name__)


class ShopOrders:
    def __init__(self, client: ShopClient, cart: ShopCart, guard: OrderGuard, http: httpx.AsyncClient) -> None:
        self._client = client
        self._cart = cart
        self._guard = guard
        self._http = http

    async def preview(self, shop: Shop, identity: UserIdentity) -> dict[str, Any]:
        settings = SettingsStore(ToolStoreClient(identity, self._http))
        address = await settings.require_delivery_address(shop)
        cart = await self._bill(shop, identity, address)
        _require_orderable(shop, cart)
        problems = _limit_problems(cart, await settings.max_order_value())
        view = cart_view(shop, address, cart, notes=problems)
        view["payment"] = CASH_ON_DELIVERY
        if problems:
            view["next_step"] = "Fix the problems in notes before ordering; no confirmation code was issued."
            return view
        view["confirmation_code"] = self._guard.issue(shop, identity, address, cart)
        view["code_valid_minutes"] = ORDER_CODE_TTL_SECONDS // 60
        view["next_step"] = (
            "Show the user every item, the full bill, the address and that payment is Cash on Delivery. "
            "Only if they clearly say yes, call place_order with this confirmation_code."
        )
        return view

    async def place(self, shop: Shop, identity: UserIdentity, confirmation_code: str) -> dict[str, Any]:
        settings = SettingsStore(ToolStoreClient(identity, self._http))
        address = await settings.require_delivery_address(shop)
        cart = await self._bill(shop, identity, address)
        self._guard.redeem(confirmation_code, shop, identity, address, cart)
        _require_orderable(shop, cart)
        problems = _limit_problems(cart, await settings.max_order_value())
        if problems:
            raise ValueError(" ".join(problems))
        return await self._checkout(shop, identity, address, cart)

    async def history(self, shop: Shop, identity: UserIdentity, active_only: bool, cursor: str | None) -> dict[str, Any]:
        """The shop's order list as it returns it; fields are passed through untouched."""
        adapter = adapter_for(shop)
        body = await self._client.call(shop, identity, adapter.ORDERS_TOOL, adapter.orders_args(active_only, cursor))
        return {"shop": shop.value, "window": adapter.ORDERS_WINDOW, "cancel_help": adapter.CANCEL_HELP, "result": body}

    async def _bill(self, shop: Shop, identity: UserIdentity, address: ChosenAddress) -> Cart:
        """The full bill: the shop's own order preview when it has one, otherwise its cart."""
        adapter = adapter_for(shop)
        preview = adapter.preview_call(address.id)
        if preview is None:
            return await self._cart.current_cart(shop, identity, address)
        tool, arguments = preview
        try:
            body = await self._client.call(shop, identity, tool, arguments, setup=adapter.session_setup(address.id))
        except ShopToolError as err:
            raise ShopToolError(
                f"{err} {shop.value} could not prepare this order for {address.label}. "
                "Try removing the last item you added, or choose another delivery address."
            ) from err
        return adapter.parse_preview(body)

    async def _checkout(self, shop: Shop, identity: UserIdentity, address: ChosenAddress, cart: Cart) -> dict[str, Any]:
        adapter = adapter_for(shop)
        try:
            body = await self._client.call(
                shop,
                identity,
                adapter.CHECKOUT_TOOL,
                adapter.checkout_args(address.id),
                setup=adapter.session_setup(address.id),
                retry=False,
            )
        except ShopToolError as err:
            # Never retry on our own: a second checkout can create a duplicate order.
            raise ShopToolError(
                f"{err} The order may or may not have gone through; check the {shop.value} app before trying again."
            ) from err
        logger.info("Order placed", extra={"shop": shop.value, "items": len(cart.items)})
        return {
            "placed": True,
            "shop": shop.value,
            "message": adapter.checkout_message(body),
            "delivering_to": address.label,
            "paid_by": CASH_ON_DELIVERY,
            "to_pay": cart.to_pay,
            "cancel_help": adapter.CANCEL_HELP,
            "shop_response": body,
        }


def _require_orderable(shop: Shop, cart: Cart) -> None:
    if not cart.items:
        raise ValueError(f"The {shop.value} cart is empty. Add items with add_to_cart first.")


def _limit_problems(cart: Cart, max_order_value: float | None) -> list[str]:
    problems = [f"{item.name} {item.size} is out of stock; remove it first." for item in cart.items if not item.in_stock]
    if max_order_value is not None and cart.to_pay_amount > max_order_value:
        problems.append(
            f"The total {cart.to_pay} is above your limit of ₹{max_order_value:,.0f}. Change it with update_settings if you want."
        )
    return problems
