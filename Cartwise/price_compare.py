"""Price comparison across shops: find the same product by name and pack size, then compare prices and unit prices."""

import re
from dataclasses import dataclass
from typing import Any

from catalog import Product, SearchResult, Variant
from constants import COMPARE_MIN_NAME_SIMILARITY, COMPARE_TOP_PRODUCTS, Shop
from shop_catalog import ShopCatalog
from toolstore_client import UserIdentity

# Unit spellings shops use, mapped to a base unit and its multiplier.
_UNITS = {
    "g": ("g", 1),
    "gm": ("g", 1),
    "gms": ("g", 1),
    "kg": ("g", 1000),
    "ml": ("ml", 1),
    "l": ("ml", 1000),
    "ltr": ("ml", 1000),
    "litre": ("ml", 1000),
    "litres": ("ml", 1000),
    "pc": ("pc", 1),
    "pcs": ("pc", 1),
    "piece": ("pc", 1),
    "pieces": ("pc", 1),
}
# "2 x 200 g", "20.2 g x 9", "500g", "1 L"; a multipack count may come before or after the size, with x or the \u00d7 sign.
_SIZE = re.compile(
    r"(?:(\d+)\s*[x\u00d7]\s*)?(\d+(?:\.\d+)?)\s*(" + "|".join(sorted(_UNITS, key=len, reverse=True)) + r")\b(?:\s*[x\u00d7]\s*(\d+))?",
    re.IGNORECASE,
)
# Words that say nothing about which product it is.
_NOISE_WORDS = {"pack", "of", "and", "with", "the", "for", "new", "combo", *_UNITS}
FEES_NOTE = "Item prices only. Delivery and other fees differ by shop; run preview_order on each shop to compare full bills."


@dataclass(frozen=True)
class Quantity:
    amount: float
    unit: str


@dataclass(frozen=True)
class Offer:
    shop: Shop
    product: Product
    variant: Variant


def parse_quantity(text: str) -> Quantity | None:
    """'1 pack (100 g)' -> 100 g, '20.2 g x 9' -> 181.8 g, '1 kg' -> 1000 g; None when no size is given."""
    quantities = [_quantity(match) for match in _SIZE.finditer(text)]
    if not quantities:
        return None
    # A weight or volume compares better than a piece count, e.g. "1 pc (35 g)".
    return next((quantity for quantity in quantities if quantity.unit != "pc"), quantities[0])


def _quantity(match: re.Match[str]) -> Quantity:
    count_before, amount, unit, count_after = match.groups()
    base_unit, factor = _UNITS[unit.lower()]
    return Quantity(round(int(count_before or count_after or 1) * float(amount) * factor, 3), base_unit)


def unit_price_text(price: float, quantity: Quantity | None) -> str | None:
    if quantity is None or quantity.amount <= 0:
        return None
    if quantity.unit == "pc":
        return f"₹{price / quantity.amount:.2f} per piece"
    return f"₹{price / quantity.amount * 100:.2f} per 100 {quantity.unit}"


def name_similarity(first: str, second: str) -> float:
    """Share of meaningful words two product names have in common (0 to 1)."""
    a, b = _name_words(first), _name_words(second)
    return len(a & b) / len(a | b) if a and b else 0.0


def best_match(offers_by_shop: dict[Shop, list[Offer]]) -> list[Offer] | None:
    """The same product on every shop: same pack size and similar names. None when no confident match exists."""
    first_shop, *other_shops = offers_by_shop
    best: tuple[float, float, list[Offer]] | None = None
    for anchor in offers_by_shop[first_shop]:
        matches = [_closest_same_size(anchor, offers_by_shop[shop]) for shop in other_shops]
        if None in matches:
            continue
        group = [anchor, *matches]
        # Prefer the closest names; between equally close groups, the cheaper one.
        ranking = (sum(name_similarity(anchor.product.name, offer.product.name) for offer in matches), -sum(o.variant.price for o in group))
        if best is None or ranking > best[:2]:
            best = (*ranking, group)
    return best[2] if best else None


def compare_query(query: str, results: dict[Shop, SearchResult]) -> dict[str, Any]:
    """One query's comparison: the matched (or closest) offer per shop and which shop is cheaper."""
    offers_by_shop = {shop: offers for shop, result in results.items() if (offers := _in_stock_offers(shop, result))}
    unavailable = [shop.value for shop in results if shop not in offers_by_shop]
    matched = best_match(offers_by_shop) if len(offers_by_shop) > 1 else None
    chosen = matched or [offers[0] for offers in offers_by_shop.values()]
    comparison: dict[str, Any] = {
        "query": query,
        "same_product": matched is not None,
        "offers": [_offer_view(offer) for offer in chosen],
        "not_available_on": unavailable,
    }
    if matched is not None:
        cheapest = min(matched, key=lambda offer: offer.variant.price)
        saving = round(max(offer.variant.price for offer in matched) - cheapest.variant.price, 2)
        comparison["cheapest_shop"] = cheapest.shop.value if saving > 0 else None
        comparison["saving"] = saving
    elif len(chosen) > 1:
        # Different products or sizes, so a price gap isn't a saving; the offers still carry unit prices.
        comparison["check"] = "These are each shop's closest result, not a confirmed match; check names and sizes with the user."
    return comparison


class PriceComparer:
    def __init__(self, catalog: ShopCatalog) -> None:
        self._catalog = catalog

    async def compare(self, identity: UserIdentity, queries: list[str]) -> dict[str, Any]:
        """Search every connected shop with an address chosen, then compare each query across them."""
        found: dict[Shop, dict[str, SearchResult]] = {}
        delivering_to: dict[str, str] = {}
        skipped: dict[str, str] = {}
        for shop in Shop:
            try:
                address, results = await self._catalog.search_results(shop, identity, queries)
            except RuntimeError as err:
                # Not connected, no address chosen or busy: compare with the shops that answered.
                skipped[shop.value] = str(err)
                continue
            found[shop], delivering_to[shop.value] = results, address.label
        if not found:
            raise RuntimeError("No shop could be searched: " + " ".join(skipped.values()))
        searched = next(iter(found.values()))
        return {
            "delivering_to": delivering_to,
            "skipped_shops": skipped,
            "comparisons": [compare_query(query, {shop: found[shop][query] for shop in found}) for query in searched],
            "note": FEES_NOTE,
        }


def _name_words(name: str) -> set[str]:
    return {word for word in re.findall(r"[a-z]+", name.lower()) if len(word) > 1 and word not in _NOISE_WORDS}


def _in_stock_offers(shop: Shop, result: SearchResult) -> list[Offer]:
    return [
        Offer(shop, product, variant)
        for product in result.products[:COMPARE_TOP_PRODUCTS]
        for variant in product.variants
        if variant.in_stock
    ]


def _closest_same_size(anchor: Offer, candidates: list[Offer]) -> Offer | None:
    size = parse_quantity(anchor.variant.size) or parse_quantity(anchor.product.name)
    if size is None:
        return None
    same_size = [offer for offer in candidates if (parse_quantity(offer.variant.size) or parse_quantity(offer.product.name)) == size]
    scored = [(name_similarity(anchor.product.name, offer.product.name), offer) for offer in same_size]
    confident = [(score, offer) for score, offer in scored if score >= COMPARE_MIN_NAME_SIMILARITY]
    return max(confident, key=lambda pair: (pair[0], -pair[1].variant.price))[1] if confident else None


def _offer_view(offer: Offer) -> dict[str, Any]:
    quantity = parse_quantity(offer.variant.size) or parse_quantity(offer.product.name)
    return {
        "shop": offer.shop.value,
        "name": offer.product.name,
        "size": offer.variant.size,
        "price": offer.variant.price,
        "mrp": offer.variant.mrp,
        "unit_price": unit_price_text(offer.variant.price, quantity),
        "item_id": offer.variant.item_id,
        "sku_id": offer.variant.sku_id,
    }
