"""A shop's cart: view, add and remove items without ever dropping the items already in it."""

import hashlib
from dataclasses import asdict
from typing import Any

import httpx

from catalog import Cart, CartItem, CartLine, ChosenAddress
from constants import MAX_BULK_ITEMS, MAX_ITEM_QUANTITY, Shop
from settings_store import SettingsStore
from shop_client import ShopClient
from shops import adapter_for
from toolstore_client import ToolStoreClient, UserIdentity


class ShopCart:
    def __init__(self, client: ShopClient, http: httpx.AsyncClient) -> None:
        self._client = client
        self._http = http

    async def view(self, shop: Shop, identity: UserIdentity) -> dict[str, Any]:
        address = await self._address(shop, identity)
        return cart_view(shop, address, await self.current_cart(shop, identity, address), notes=[])

    async def add(self, shop: Shop, identity: UserIdentity, additions: list[CartLine]) -> dict[str, Any]:
        """Add one or many items with a single cart update; items already in the cart are kept."""
        _validate_additions(additions)
        address = await self._address(shop, identity)
        cart = await self.current_cart(shop, identity, address)
        lines, wanted = _lines_with_additions(cart, additions)
        updated = await self._change(shop, identity, address, keep=lines, removed=[])
        return cart_view(shop, address, updated, notes=_shortfall_notes(shop, updated, wanted))

    async def remove(self, shop: Shop, identity: UserIdentity, item_id: str) -> dict[str, Any]:
        address = await self._address(shop, identity)
        cart = await self.current_cart(shop, identity, address)
        lines = [CartLine(item.item_id, item.sku_id, item.quantity) for item in cart.items]
        removed = [line for line in lines if line.item_id == item_id]
        if not removed:
            raise ValueError(f"Item '{item_id}' is not in the {shop.value} cart. Run get_cart to see what is in it.")
        keep = [line for line in lines if line.item_id != item_id]
        updated = await self._change(shop, identity, address, keep=keep, removed=removed)
        return cart_view(shop, address, updated, notes=[])

    async def _address(self, shop: Shop, identity: UserIdentity) -> ChosenAddress:
        return await SettingsStore(ToolStoreClient(identity, self._http)).require_delivery_address(shop)

    async def current_cart(self, shop: Shop, identity: UserIdentity, address: ChosenAddress) -> Cart:
        adapter = adapter_for(shop)
        body = await self._client.call(shop, identity, adapter.CART_TOOL, {}, setup=adapter.session_setup(address.id))
        return adapter.parse_cart(body)

    async def _change(
        self, shop: Shop, identity: UserIdentity, address: ChosenAddress, keep: list[CartLine], removed: list[CartLine]
    ) -> Cart:
        """Send the change the way the shop expects; the result is the cart as the shop now holds it."""
        adapter = adapter_for(shop)
        tool, arguments = adapter.cart_update(address.id, device_key(identity), keep, removed)
        body = await self._client.call(shop, identity, tool, arguments, setup=adapter.session_setup(address.id))
        return adapter.parse_cart_reply(tool, body) or await self.current_cart(shop, identity, address)


def device_key(identity: UserIdentity) -> str:
    """A stable per-user key for shops that file carts by device; a hash, so it carries no personal data."""
    return "cartwise-" + hashlib.sha256(identity.user_id.encode()).hexdigest()[:32]


def _validate_additions(additions: list[CartLine]) -> None:
    if not additions:
        raise ValueError("Say which items to add, using item_id and sku_id from search_products.")
    if len(additions) > MAX_BULK_ITEMS:
        raise ValueError(f"Add at most {MAX_BULK_ITEMS} items at a time.")
    for addition in additions:
        if not 1 <= addition.quantity <= MAX_ITEM_QUANTITY:
            raise ValueError(f"Quantity must be between 1 and {MAX_ITEM_QUANTITY} (item {addition.item_id}).")


def _lines_with_additions(cart: Cart, additions: list[CartLine]) -> tuple[list[CartLine], dict[str, int]]:
    """Every current cart item plus the additions; returns the lines and the total wanted for each added item."""
    held = {item.item_id: item for item in cart.items}
    wanted: dict[str, int] = {}
    new_lines: dict[str, CartLine] = {}
    for addition in additions:
        wanted[addition.item_id] = wanted.get(addition.item_id, held[addition.item_id].quantity if addition.item_id in held else 0)
        wanted[addition.item_id] += addition.quantity
        if addition.item_id not in held:
            new_lines.setdefault(addition.item_id, addition)
    for item_id, total in wanted.items():
        _check_limit(held.get(item_id), item_id, total)
    lines = [CartLine(item.item_id, item.sku_id, wanted.get(item.item_id, item.quantity)) for item in cart.items]
    lines += [CartLine(line.item_id, line.sku_id, wanted[item_id]) for item_id, line in new_lines.items()]
    return lines, wanted


def _check_limit(existing: CartItem | None, item_id: str, total: int) -> None:
    limit = min(MAX_ITEM_QUANTITY, existing.max_quantity) if existing and existing.max_quantity else MAX_ITEM_QUANTITY
    if total > limit:
        name = existing.name if existing else item_id
        raise ValueError(f"Only {limit} of {name} are allowed per order; that would make {total}.")


def _shortfall_notes(shop: Shop, cart: Cart, wanted: dict[str, int]) -> list[str]:
    """Say so when the shop kept less of an item than asked, instead of hiding it."""
    held = {item.item_id: item for item in cart.items}
    notes = []
    for item_id, total in wanted.items():
        item = held.get(item_id)
        if item is None:
            notes.append(f"{shop.value} did not add item {item_id}; it may be out of stock at this address.")
        elif item.quantity < total:
            notes.append(f"{shop.value} only allowed {item.quantity} of {item.name} (asked for {total}).")
    return notes


def cart_view(shop: Shop, address: ChosenAddress, cart: Cart, notes: list[str]) -> dict[str, Any]:
    return {
        "shop": shop.value,
        "delivering_to": address.label,
        "items": [asdict(item) for item in cart.items],
        "bill": [asdict(line) for line in cart.bill],
        "to_pay": cart.to_pay,
        "to_pay_amount": cart.to_pay_amount,
        "notes": notes,
    }
