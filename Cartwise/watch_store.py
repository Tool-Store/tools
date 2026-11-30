"""The user's watch list, kept in Tool Store user data."""

from dataclasses import asdict, dataclass

from constants import USER_DATA_WATCH_LIST_KEY, Shop
from toolstore_client import ToolStoreClient


@dataclass(frozen=True)
class WatchedItem:
    watch_id: str
    shop: Shop
    # The search text that found the item; re-running it is how the item is checked again.
    query: str
    item_id: str
    sku_id: str | None
    name: str
    size: str
    last_price: float
    last_in_stock: bool
    added_at: float
    last_checked_at: float


class WatchStore:
    def __init__(self, toolstore: ToolStoreClient) -> None:
        self._toolstore = toolstore

    async def items(self) -> list[WatchedItem]:
        saved = (await self._toolstore.get_user_data()).get(USER_DATA_WATCH_LIST_KEY) or []
        return [WatchedItem(**{**record, "shop": Shop(record["shop"])}) for record in saved]

    async def save_all(self, items: list[WatchedItem]) -> None:
        data = await self._toolstore.get_user_data()
        records = [{**asdict(item), "shop": item.shop.value} for item in items]
        await self._toolstore.save_user_data({**data, USER_DATA_WATCH_LIST_KEY: records})
