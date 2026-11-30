"""Delivery addresses and product search on a shop, in shop-neutral shapes."""

from dataclasses import asdict
from typing import Any

import httpx

from catalog import Address, ChosenAddress, SearchResult
from constants import MAX_ADDRESS_PAGES, MAX_BULK_ITEMS, MAX_QUERY_LENGTH, MAX_SIMILAR_PRODUCTS, Shop
from settings_store import SettingsStore
from shop_client import ShopClient
from shops import adapter_for
from toolstore_client import ToolStoreClient, UserIdentity


class ShopCatalog:
    def __init__(self, client: ShopClient, http: httpx.AsyncClient) -> None:
        self._client = client
        self._http = http

    def _settings(self, identity: UserIdentity) -> SettingsStore:
        return SettingsStore(ToolStoreClient(identity, self._http))

    async def list_addresses(self, shop: Shop, identity: UserIdentity) -> list[Address]:
        adapter = adapter_for(shop)
        addresses: list[Address] = []
        for page in range(1, MAX_ADDRESS_PAGES + 1):
            body = await self._client.call(shop, identity, adapter.ADDRESSES_TOOL, adapter.addresses_args(page))
            page_addresses, has_more = adapter.parse_addresses(body)
            addresses.extend(page_addresses)
            if not has_more:
                break
        return addresses

    async def set_delivery_address(self, shop: Shop, identity: UserIdentity, address_id: str) -> Address:
        address = next((a for a in await self.list_addresses(shop, identity) if a.id == address_id), None)
        if address is None:
            raise ValueError(f"No saved {shop.value} address has id '{address_id}'. Run list_addresses to see the valid ids.")
        await self._settings(identity).save_delivery_address(shop, address)
        return address

    async def search(self, shop: Shop, identity: UserIdentity, queries: list[str]) -> dict[str, Any]:
        """Search one or many products in one go, on one session, using the shop's bulk search when it has one."""
        address, results = await self.search_results(shop, identity, queries)
        return {
            "shop": shop.value,
            "delivering_to": address.label,
            "results": [
                {
                    "query": query,
                    "products": [asdict(product) for product in result.products],
                    "similar_products": [asdict(product) for product in result.similar_products[:MAX_SIMILAR_PRODUCTS]],
                }
                for query, result in results.items()
            ],
        }

    async def search_results(self, shop: Shop, identity: UserIdentity, queries: list[str]) -> tuple[ChosenAddress, dict[str, SearchResult]]:
        """The chosen address and each distinct query's results, as shop-neutral objects."""
        queries = _validated_queries(queries)
        address = await self._settings(identity).require_delivery_address(shop)
        adapter = adapter_for(shop)
        calls = adapter.search_calls(address.id, queries)
        bodies = await self._client.call_many(shop, identity, calls, setup=adapter.session_setup(address.id))
        return address, dict(zip(queries, adapter.parse_searches(queries, bodies), strict=True))


def _validated_queries(queries: list[str]) -> list[str]:
    if not queries:
        raise ValueError("Say what to search for, like ['amul butter'].")
    if len(queries) > MAX_BULK_ITEMS:
        raise ValueError(f"Search at most {MAX_BULK_ITEMS} products at a time.")
    # Repeated queries are searched once.
    return list(dict.fromkeys(_validated_query(query) for query in queries))


def _validated_query(query: str) -> str:
    cleaned = query.strip()
    if not cleaned:
        raise ValueError("Search text can't be empty. Say what to search for, like 'amul butter'.")
    if len(cleaned) > MAX_QUERY_LENGTH:
        raise ValueError(f"Search text is too long; keep it under {MAX_QUERY_LENGTH} characters.")
    return cleaned
