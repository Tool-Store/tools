"""Watch list: remember products, then report back-in-stock items and price drops when the user asks."""

import secrets
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import httpx

from catalog import SearchResult, Variant
from constants import MAX_BULK_ITEMS, MAX_WATCH_ITEMS, WATCH_CHECK_INTERVAL_SECONDS, Shop
from shop_catalog import ShopCatalog
from toolstore_client import ToolStoreClient, UserIdentity
from watch_store import WatchedItem, WatchStore

_OUTCOMES = ("back_in_stock", "price_drops", "out_of_stock", "not_found", "unchanged")


class WatchList:
    def __init__(self, catalog: ShopCatalog, http: httpx.AsyncClient, clock: Callable[[], float] = time.time) -> None:
        self._catalog = catalog
        self._http = http
        self._clock = clock

    def _store(self, identity: UserIdentity) -> WatchStore:
        return WatchStore(ToolStoreClient(identity, self._http))

    async def add(self, shop: Shop, identity: UserIdentity, item_id: str, query: str) -> dict[str, Any]:
        """Watch a variant found by `query`; watching it again just refreshes its saved price and stock."""
        store = self._store(identity)
        items = await store.items()
        existing = next((item for item in items if item.shop == shop and item.item_id == item_id), None)
        if existing is None and len(items) >= MAX_WATCH_ITEMS:
            raise ValueError(f"The watch list is full ({MAX_WATCH_ITEMS} items). Remove one with remove_from_watch_list first.")
        _, results = await self._catalog.search_results(shop, identity, [query])
        saved_query, result = next(iter(results.items()))
        found = _find_variant(result, item_id)
        if found is None:
            raise ValueError(f"Item '{item_id}' was not in the {shop.value} results for '{query}'. Use the search text that found it.")
        name, variant = found
        now = self._clock()
        item = WatchedItem(
            watch_id=existing.watch_id if existing else secrets.token_hex(4),
            shop=shop,
            query=saved_query,
            item_id=item_id,
            sku_id=variant.sku_id,
            name=name,
            size=variant.size,
            last_price=variant.price,
            last_in_stock=variant.in_stock,
            added_at=existing.added_at if existing else now,
            last_checked_at=now,
        )
        await store.save_all([other for other in items if other is not existing] + [item])
        return {"watching": _item_view(item), "watch_list_size": len(items) + (existing is None)}

    async def remove(self, identity: UserIdentity, watch_id: str) -> dict[str, Any]:
        store = self._store(identity)
        items = await store.items()
        remaining = [item for item in items if item.watch_id != watch_id]
        if len(remaining) == len(items):
            raise ValueError(f"No watched item has id '{watch_id}'. Run list_watch_list to see the ids.")
        await store.save_all(remaining)
        return {"removed": watch_id, "watch_list_size": len(remaining)}

    async def list_items(self, identity: UserIdentity) -> dict[str, Any]:
        items = await self._store(identity).items()
        return {"items": [_item_view(item) for item in items], "limit": MAX_WATCH_ITEMS}

    async def check(self, identity: UserIdentity) -> dict[str, Any]:
        """Re-check items not checked in the last 15 minutes and report what changed since the last check."""
        store = self._store(identity)
        items = await store.items()
        now = self._clock()
        due = [item for item in items if now - item.last_checked_at >= WATCH_CHECK_INTERVAL_SECONDS]
        due_ids = {item.watch_id for item in due}
        report: dict[str, Any] = {outcome: [] for outcome in _OUTCOMES}
        report["checked_later"] = [_waiting_view(item, now) for item in items if item.watch_id not in due_ids]
        report["errors"] = {}
        updated: dict[str, WatchedItem] = {}
        for shop in {item.shop for item in due}:
            await self._check_shop(identity, shop, [item for item in due if item.shop == shop], now, report, updated)
        await store.save_all([updated.get(item.watch_id, item) for item in items])
        return report

    async def _check_shop(
        self,
        identity: UserIdentity,
        shop: Shop,
        items: list[WatchedItem],
        now: float,
        report: dict[str, Any],
        updated: dict[str, WatchedItem],
    ) -> None:
        try:
            results = await self._search_all(shop, identity, sorted({item.query for item in items}))
        except RuntimeError as err:
            # Leave these items unchecked so they are tried again next time.
            report["errors"][shop.value] = str(err)
            return
        for item in items:
            outcome, fresh = _check_item(item, results.get(item.query), now)
            updated[item.watch_id] = fresh
            report[outcome].append(_change_view(item, fresh))

    async def _search_all(self, shop: Shop, identity: UserIdentity, queries: list[str]) -> dict[str, SearchResult]:
        """Bulk search in chunks, since one search takes at most MAX_BULK_ITEMS queries."""
        results: dict[str, SearchResult] = {}
        for start in range(0, len(queries), MAX_BULK_ITEMS):
            _, chunk = await self._catalog.search_results(shop, identity, queries[start : start + MAX_BULK_ITEMS])
            results.update(chunk)
        return results


def _find_variant(result: SearchResult | None, item_id: str) -> tuple[str, Variant] | None:
    if result is None:
        return None
    return next(
        ((product.name, variant) for product in result.products for variant in product.variants if variant.item_id == item_id), None
    )


def _check_item(item: WatchedItem, result: SearchResult | None, now: float) -> tuple[str, WatchedItem]:
    found = _find_variant(result, item.item_id)
    if found is None:
        return "not_found", replace(item, last_checked_at=now)
    _, variant = found
    fresh = replace(item, last_price=variant.price, last_in_stock=variant.in_stock, last_checked_at=now)
    if not variant.in_stock:
        return "out_of_stock", fresh
    if not item.last_in_stock:
        return "back_in_stock", fresh
    if variant.price < item.last_price:
        return "price_drops", fresh
    return "unchanged", fresh


def _item_view(item: WatchedItem) -> dict[str, Any]:
    return {
        "watch_id": item.watch_id,
        "shop": item.shop.value,
        "name": item.name,
        "size": item.size,
        "price": item.last_price,
        "in_stock": item.last_in_stock,
        "item_id": item.item_id,
        "sku_id": item.sku_id,
    }


def _change_view(before: WatchedItem, after: WatchedItem) -> dict[str, Any]:
    return {**_item_view(after), "previous_price": before.last_price, "was_in_stock": before.last_in_stock}


def _waiting_view(item: WatchedItem, now: float) -> dict[str, Any]:
    minutes = max(1, round((item.last_checked_at + WATCH_CHECK_INTERVAL_SECONDS - now) / 60))
    return {"watch_id": item.watch_id, "name": item.name, "next_check_in_minutes": minutes}
