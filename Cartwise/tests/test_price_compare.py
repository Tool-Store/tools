import pytest

from catalog import Product, SearchResult, Variant
from constants import Shop
from price_compare import Offer, PriceComparer, Quantity, best_match, compare_query, name_similarity, parse_quantity, unit_price_text

pytestmark = pytest.mark.anyio


def _product(name: str, size: str, price: float, *, item_id: str | None = None, in_stock: bool = True) -> Product:
    variant = Variant(item_id or f"{name}-{size}", "sku", size, price, price, "", in_stock, None)
    return Product(product_id=variant.item_id, name=name, brand="", variants=(variant,))


def _offers(shop: Shop, *products: Product) -> list[Offer]:
    return [Offer(shop, product, product.variants[0]) for product in products]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("100 g", Quantity(100, "g")),
        ("1 pack (100 g)", Quantity(100, "g")),
        ("1 kg", Quantity(1000, "g")),
        ("2 x 500 ml", Quantity(1000, "ml")),
        ("2 \u00d7 200 g", Quantity(400, "g")),
        ("1 L", Quantity(1000, "ml")),
        ("6 pcs", Quantity(6, "pc")),
        ("20.2 g x 9", Quantity(181.8, "g")),
        ("1 pc (35 g)", Quantity(35, "g")),
        ("1 Combo", None),
    ],
)
def test_parse_quantity_reads_common_pack_sizes(text, expected) -> None:
    assert parse_quantity(text) == expected


def test_unit_price_is_per_100_units_or_per_piece() -> None:
    assert unit_price_text(66, Quantity(100, "g")) == "₹66.00 per 100 g"
    assert unit_price_text(120, Quantity(6, "pc")) == "₹20.00 per piece"
    assert unit_price_text(50, None) is None


def test_name_similarity_ignores_sizes_and_filler_words() -> None:
    assert name_similarity("Amul Pasteurised Butter 100 g", "Amul Pasteurised Butter (Pack of 1)") == 1.0
    assert name_similarity("Amul Butter", "Mother Dairy Butter") == pytest.approx(1 / 4)


def test_best_match_pairs_the_same_product_and_size() -> None:
    instamart = _offers(Shop.INSTAMART, _product("Amul Pasteurised Butter", "100 g", 66), _product("Amul Butter", "500 g", 285))
    zepto = _offers(
        Shop.ZEPTO, _product("Amul Butter Pasteurised", "1 pack (500 g)", 275), _product("Amul Pasteurised Butter", "100 g", 60)
    )
    group = best_match({Shop.INSTAMART: instamart, Shop.ZEPTO: zepto})
    assert [offer.variant.size for offer in group] == ["100 g", "100 g"]


def test_best_match_refuses_different_sizes_or_different_products() -> None:
    instamart = _offers(Shop.INSTAMART, _product("Amul Butter", "100 g", 66))
    assert best_match({Shop.INSTAMART: instamart, Shop.ZEPTO: _offers(Shop.ZEPTO, _product("Amul Butter", "500 g", 280))}) is None
    assert best_match({Shop.INSTAMART: instamart, Shop.ZEPTO: _offers(Shop.ZEPTO, _product("Milky Mist Cheese", "100 g", 99))}) is None


def test_compare_query_names_the_cheaper_shop_and_the_saving() -> None:
    results = {
        Shop.INSTAMART: SearchResult((_product("Amul Pasteurised Butter", "100 g", 66),), ()),
        Shop.ZEPTO: SearchResult((_product("Amul Pasteurised Butter", "1 pack (100 g)", 60),), ()),
    }
    comparison = compare_query("amul butter", results)
    assert comparison["same_product"] is True
    assert (comparison["cheapest_shop"], comparison["saving"]) == ("zepto", 6)
    assert comparison["offers"][1]["unit_price"] == "₹60.00 per 100 g"


def test_without_a_confident_match_it_shows_closest_results_and_asks_to_check() -> None:
    results = {
        Shop.INSTAMART: SearchResult((_product("Fresh Tomato", "500 g", 20),), ()),
        Shop.ZEPTO: SearchResult((_product("Organically Grown Tomato Hybrid", "1 kg", 32),), ()),
    }
    comparison = compare_query("tomato", results)
    assert comparison["same_product"] is False
    assert "check names and sizes" in comparison["check"]


def test_out_of_stock_only_shops_are_listed_as_unavailable() -> None:
    results = {
        Shop.INSTAMART: SearchResult((_product("Amul Butter", "100 g", 66),), ()),
        Shop.ZEPTO: SearchResult((_product("Amul Butter", "100 g", 60, in_stock=False),), ()),
    }
    comparison = compare_query("butter", results)
    assert comparison["not_available_on"] == ["zepto"]
    assert "cheapest_shop" not in comparison


class FakeCatalog:
    def __init__(self, results: dict[Shop, SearchResult], failing: dict[Shop, str]) -> None:
        self.results = results
        self.failing = failing

    async def search_results(self, shop, identity, queries):
        if shop in self.failing:
            raise RuntimeError(self.failing[shop])
        return type("Address", (), {"label": shop.value.title()})(), {"butter": self.results[shop]}


async def test_comparer_uses_the_shops_that_answer_and_says_why_others_were_skipped(identity) -> None:
    catalog = FakeCatalog(
        {Shop.INSTAMART: SearchResult((_product("Amul Butter", "100 g", 66),), ())}, {Shop.ZEPTO: "zepto is not connected."}
    )
    report = await PriceComparer(catalog).compare(identity, ["butter"])
    assert report["skipped_shops"] == {"zepto": "zepto is not connected."}
    assert report["delivering_to"] == {"instamart": "Instamart"}
    assert report["comparisons"][0]["offers"][0]["shop"] == "instamart"


async def test_comparer_fails_clearly_when_no_shop_answers(identity) -> None:
    catalog = FakeCatalog({}, {Shop.INSTAMART: "instamart is not connected.", Shop.ZEPTO: "zepto is not connected."})
    with pytest.raises(RuntimeError, match="No shop could be searched"):
        await PriceComparer(catalog).compare(identity, ["butter"])


def test_equal_prices_name_no_cheaper_shop() -> None:
    results = {
        Shop.INSTAMART: SearchResult((_product("Hybrid Tomato", "500 g", 20),), ()),
        Shop.ZEPTO: SearchResult((_product("Tomato Hybrid", "500 g", 20),), ()),
    }
    comparison = compare_query("tomato", results)
    assert (comparison["cheapest_shop"], comparison["saving"]) == (None, 0)


def test_different_products_name_no_cheaper_shop() -> None:
    results = {
        Shop.INSTAMART: SearchResult((_product("Amul Butter", "500 g", 280),), ()),
        Shop.ZEPTO: SearchResult((_product("Amul Butter", "100 g", 60),), ()),
    }
    comparison = compare_query("butter", results)
    assert comparison["same_product"] is False
    assert "cheapest_shop" not in comparison
    assert "saving" not in comparison
    assert [offer["unit_price"] for offer in comparison["offers"]] == ["₹56.00 per 100 g", "₹60.00 per 100 g"]
