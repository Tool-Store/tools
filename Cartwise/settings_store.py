"""The user's Cartwise choices kept in Tool Store user data, such as the delivery address per shop."""

from dataclasses import asdict

from catalog import Address, ChosenAddress
from constants import USER_DATA_ADDRESSES_KEY, USER_DATA_MAX_ORDER_VALUE_KEY, Shop
from toolstore_client import ToolStoreClient


class SettingsStore:
    def __init__(self, toolstore: ToolStoreClient) -> None:
        self._toolstore = toolstore

    async def delivery_address(self, shop: Shop) -> ChosenAddress | None:
        data = await self._toolstore.get_user_data()
        saved = (data.get(USER_DATA_ADDRESSES_KEY) or {}).get(shop.value)
        return ChosenAddress(id=saved["id"], label=saved["label"]) if saved else None

    async def require_delivery_address(self, shop: Shop) -> ChosenAddress:
        address = await self.delivery_address(shop)
        if address is None:
            raise RuntimeError(f"Choose a delivery address for {shop.value} first: run list_addresses, then set_delivery_address.")
        return address

    async def save_delivery_address(self, shop: Shop, address: Address) -> None:
        # Only the id and label are kept; the street line stays with the shop.
        chosen = ChosenAddress(id=address.id, label=address.label)
        data = await self._toolstore.get_user_data()
        addresses = {**(data.get(USER_DATA_ADDRESSES_KEY) or {}), shop.value: asdict(chosen)}
        await self._toolstore.save_user_data({**data, USER_DATA_ADDRESSES_KEY: addresses})

    async def max_order_value(self) -> float | None:
        """The user's own order ceiling in rupees; None means no limit (the default)."""
        return (await self._toolstore.get_user_data()).get(USER_DATA_MAX_ORDER_VALUE_KEY)

    async def save_max_order_value(self, rupees: float | None) -> None:
        data = await self._toolstore.get_user_data()
        await self._toolstore.save_user_data({**data, USER_DATA_MAX_ORDER_VALUE_KEY: rupees})
