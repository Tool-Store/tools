import pytest

from catalog import ChosenAddress, Product, SearchResult, Variant
from constants import MAX_BULK_ITEMS, MAX_WATCH_ITEMS, WATCH_CHECK_INTERVAL_SECONDS, Shop
from watch_list import WatchList

pytestmark = pytest.mark.anyio


class FakeCatalog:
    """Answers searches from a per-shop table of item_id -> (price, in_stock); records each search."""

    def __init__(self) -> None:
        self.stock: dict[Shop, dict[str, tuple[float, bool]]] = {Shop.INSTAMART: {}, Shop.ZEPTO: {}}
        self.searches: list[tuple[Shop, list[str]]] = []
        self.failing: set[Shop] = set()

    async def search_results(self, shop, identity, queries):
        self.searches.append((shop, list(queries)))
        if shop in self.failing:
            raise RuntimeError(f"{shop.value} is busy right now.")
        return ChosenAddress("a1", "Home"), {query.strip(): self._result(shop) for query in queries}

    def _result(self, shop: Shop) -> SearchResult:
        products = tuple(
            Product(item_id, f"Item {item_id}", "", (Variant(item_id, f"sku-{item_id}", "100 g", price, price, "", in_stock, None),))
            for item_id, (price, in_stock) in self.stock[shop].items()
        )
        return SearchResult(products, ())


@pytest.fixture
def catalog() -> FakeCatalog:
    return FakeCatalog()


@pytest.fixture
def watch(catalog, http, clock) -> WatchList:
    return WatchList(catalog, http, clock=clock)


async def _add(watch: WatchList, catalog: FakeCatalog, identity, item_id: str, price: float = 50.0, in_stock: bool = True) -> dict:
    catalog.stock[Shop.INSTAMART][item_id] = (price, in_stock)
    return await watch.add(Shop.INSTAMART, identity, item_id, f" query {item_id} ")


async def test_add_saves_the_current_price_and_stock(watch, catalog, identity) -> None:
    added = await _add(watch, catalog, identity, "A", price=66.0)
    assert added["watching"]["price"] == 66.0
    assert added["watching"]["sku_id"] == "sku-A"
    assert (await watch.list_items(identity))["items"][0]["name"] == "Item A"


async def test_adding_the_same_item_again_refreshes_it_and_keeps_its_id(watch, catalog, identity) -> None:
    first = await _add(watch, catalog, identity, "A", price=66.0)
    second = await _add(watch, catalog, identity, "A", price=60.0)
    assert second["watching"]["watch_id"] == first["watching"]["watch_id"]
    assert second["watch_list_size"] == 1


async def test_add_refuses_items_the_search_does_not_return(watch, catalog, identity) -> None:
    with pytest.raises(ValueError, match="was not in the instamart results"):
        await watch.add(Shop.INSTAMART, identity, "missing", "butter")


async def test_the_watch_list_has_a_size_limit(watch, catalog, identity) -> None:
    for n in range(MAX_WATCH_ITEMS):
        await _add(watch, catalog, identity, f"I{n}")
    with pytest.raises(ValueError, match="watch list is full"):
        await _add(watch, catalog, identity, "one-more")


async def test_remove_drops_the_item_and_rejects_unknown_ids(watch, catalog, identity) -> None:
    watch_id = (await _add(watch, catalog, identity, "A"))["watching"]["watch_id"]
    assert (await watch.remove(identity, watch_id))["watch_list_size"] == 0
    with pytest.raises(ValueError, match="No watched item"):
        await watch.remove(identity, watch_id)


async def test_items_checked_recently_wait_and_the_shop_is_not_asked(watch, catalog, identity) -> None:
    await _add(watch, catalog, identity, "A")
    searches_before = len(catalog.searches)
    report = await watch.check(identity)
    assert report["checked_later"][0]["next_check_in_minutes"] == WATCH_CHECK_INTERVAL_SECONDS // 60
    assert len(catalog.searches) == searches_before


async def test_check_reports_back_in_stock_price_drops_and_stock_outs(watch, catalog, identity, clock) -> None:
    await _add(watch, catalog, identity, "back", in_stock=False)
    await _add(watch, catalog, identity, "cheaper", price=80.0)
    await _add(watch, catalog, identity, "gone")
    await _add(watch, catalog, identity, "same", price=40.0)
    catalog.stock[Shop.INSTAMART].update({"back": (50.0, True), "cheaper": (70.0, True), "gone": (50.0, False)})
    clock.now += WATCH_CHECK_INTERVAL_SECONDS
    report = await watch.check(identity)
    assert [item["item_id"] for item in report["back_in_stock"]] == ["back"]
    assert [(item["item_id"], item["previous_price"], item["price"]) for item in report["price_drops"]] == [("cheaper", 80.0, 70.0)]
    assert [item["item_id"] for item in report["out_of_stock"]] == ["gone"]
    assert [item["item_id"] for item in report["unchanged"]] == ["same"]


async def test_items_no_longer_listed_are_reported_as_not_found(watch, catalog, identity, clock) -> None:
    await _add(watch, catalog, identity, "A")
    del catalog.stock[Shop.INSTAMART]["A"]
    clock.now += WATCH_CHECK_INTERVAL_SECONDS
    assert [item["item_id"] for item in (await watch.check(identity))["not_found"]] == ["A"]


async def test_a_busy_shop_is_reported_and_its_items_stay_due(watch, catalog, identity, clock) -> None:
    await _add(watch, catalog, identity, "A")
    catalog.failing.add(Shop.INSTAMART)
    clock.now += WATCH_CHECK_INTERVAL_SECONDS
    assert (await watch.check(identity))["errors"] == {"instamart": "instamart is busy right now."}
    catalog.failing.clear()
    assert [item["item_id"] for item in (await watch.check(identity))["unchanged"]] == ["A"]


async def test_many_items_are_checked_in_bulk_chunks(watch, catalog, identity, clock) -> None:
    for n in range(MAX_BULK_ITEMS + 5):
        await _add(watch, catalog, identity, f"I{n}")
    searches_before = len(catalog.searches)
    clock.now += WATCH_CHECK_INTERVAL_SECONDS
    report = await watch.check(identity)
    chunk_sizes = [len(queries) for _, queries in catalog.searches[searches_before:]]
    assert chunk_sizes == [MAX_BULK_ITEMS, 5]
    assert len(report["unchanged"]) == MAX_BULK_ITEMS + 5
