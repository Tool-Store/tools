import pytest

from catalog import Address
from constants import MAX_SIMILAR_PRODUCTS, Shop
from settings_store import SettingsStore
from shop_catalog import ShopCatalog
from toolstore_client import ToolStoreClient

pytestmark = pytest.mark.anyio


def _address(address_id: str, tag: str) -> dict:
    return {"id": address_id, "addressTag": tag, "addressLine": f"{tag} street"}


def _product(index: int) -> dict:
    variation = {"spinId": f"S{index}", "skuId": f"K{index}", "price": {"mrp": 10}, "isInStockAndAvailable": True}
    return {"productId": f"P{index}", "displayName": f"Item {index}", "brand": "B", "variations": [variation]}


class FakeShopClient:
    """Answers shop tool calls from canned bodies and records what was asked."""

    def __init__(self, address_pages: list[list[dict]]) -> None:
        self.address_pages = address_pages
        self.search_body: dict = {"products": [_product(1)], "similarProducts": [_product(i) for i in range(20)]}
        self.calls: list[tuple[str, dict]] = []

    async def call_many(self, shop, identity, calls, setup=()) -> list[dict]:
        return [await self.call(shop, identity, tool, arguments, setup=setup) for tool, arguments in calls]

    async def call(self, shop, identity, tool, arguments, setup=()) -> dict:
        self.calls.append((tool, arguments))
        if tool == "get_addresses":
            page = arguments["page"]
            return {"addresses": self.address_pages[page - 1], "pagination": {"hasMore": page < len(self.address_pages)}}
        return self.search_body


@pytest.fixture
def shop_client() -> FakeShopClient:
    return FakeShopClient([[_address("a1", "Home"), _address("a2", "Work")], [_address("a3", "Other")]])


@pytest.fixture
def catalog(shop_client, http) -> ShopCatalog:
    return ShopCatalog(shop_client, http)


async def test_list_addresses_reads_every_page(catalog, identity) -> None:
    addresses = await catalog.list_addresses(Shop.INSTAMART, identity)
    assert [a.id for a in addresses] == ["a1", "a2", "a3"]


async def test_set_delivery_address_saves_a_known_address(catalog, identity, http) -> None:
    assert await catalog.set_delivery_address(Shop.INSTAMART, identity, "a3") == Address("a3", "Other", "Other street")
    saved = await SettingsStore(ToolStoreClient(identity, http)).delivery_address(Shop.INSTAMART)
    assert saved.id == "a3"


async def test_set_delivery_address_rejects_unknown_ids(catalog, identity) -> None:
    with pytest.raises(ValueError, match="list_addresses"):
        await catalog.set_delivery_address(Shop.INSTAMART, identity, "made-up")


async def test_search_needs_a_delivery_address_first(catalog, identity, shop_client) -> None:
    with pytest.raises(RuntimeError, match="set_delivery_address"):
        await catalog.search(Shop.INSTAMART, identity, ["butter"])
    assert shop_client.calls == []


async def test_search_uses_the_chosen_address_and_says_where_it_delivers(catalog, identity, shop_client) -> None:
    await catalog.set_delivery_address(Shop.INSTAMART, identity, "a2")
    result = await catalog.search(Shop.INSTAMART, identity, ["  butter "])
    assert shop_client.calls[-1] == ("search_products", {"addressId": "a2", "query": "butter"})
    assert result["delivering_to"] == "Work"
    assert result["results"][0]["query"] == "butter"
    assert result["results"][0]["products"][0]["name"] == "Item 1"
    assert len(result["results"][0]["similar_products"]) == MAX_SIMILAR_PRODUCTS


@pytest.mark.parametrize("queries", [[], [""], ["   "], ["x" * 300], ["q"] * 16])
async def test_search_rejects_empty_huge_or_too_many_queries(catalog, identity, queries) -> None:
    with pytest.raises(ValueError):
        await catalog.search(Shop.INSTAMART, identity, queries)


async def test_bulk_search_returns_one_result_per_distinct_query(catalog, identity, shop_client) -> None:
    await catalog.set_delivery_address(Shop.INSTAMART, identity, "a1")
    result = await catalog.search(Shop.INSTAMART, identity, ["butter", "bread", "butter"])
    assert [r["query"] for r in result["results"]] == ["butter", "bread"]
    assert [tool for tool, _ in shop_client.calls].count("search_products") == 2
