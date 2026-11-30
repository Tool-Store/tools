import pytest

from catalog import Address, BillLine, CartItem, CartLine, Variant
from shops import instamart


def _variation(**overrides) -> dict:
    variation = {
        "spinId": "SPIN1",
        "skuId": "SKU1",
        "quantityDescription": "100 g",
        "price": {"mrp": 66, "offerPrice": 60, "unitLevelPrice": "60/100 g"},
        "isInStockAndAvailable": True,
        "maxQuantity": 1,
    }
    return {**variation, **overrides}


def _product(name: str, variations: list[dict]) -> dict:
    return {"productId": f"P-{name}", "displayName": name, "brand": "Amul", "variations": variations}


def test_parse_addresses_uses_tag_then_category_as_label() -> None:
    body = {
        "addresses": [
            {"id": "a1", "addressTag": "Home", "addressCategory": "Home", "addressLine": "Street 1"},
            {"id": "a2", "addressTag": "", "addressCategory": "Work", "addressLine": "Street 2"},
        ],
        "pagination": {"hasMore": True},
    }
    addresses, has_more = instamart.parse_addresses(body)
    assert addresses == [Address("a1", "Home", "Street 1"), Address("a2", "Work", "Street 2")]
    assert has_more is True


def test_parse_addresses_handles_an_empty_account() -> None:
    assert instamart.parse_addresses({"addresses": [], "pagination": {"hasMore": False}}) == ([], False)


def test_parse_search_maps_prices_sizes_and_stock() -> None:
    body = {"products": [_product("Butter", [_variation()])], "similarProducts": [_product("Ghee", [_variation(spinId="S2")])]}
    result = instamart.parse_searches(["butter"], [body])[0]
    assert result.products[0].name == "Butter"
    assert result.products[0].variants == (Variant("SPIN1", "SKU1", "100 g", 66.0, 60.0, "60/100 g", True, 1),)
    assert result.similar_products[0].variants[0].item_id == "S2"


def test_offer_price_falls_back_to_mrp_and_stock_defaults_to_false() -> None:
    variation = _variation(price={"mrp": 50}, isInStockAndAvailable=None)
    variant = instamart.parse_searches(["milk"], [{"products": [_product("Milk", [variation])]}])[0].products[0].variants[0]
    assert (variant.price, variant.in_stock) == (50.0, False)


def _cart_body() -> dict:
    return {
        "items": [
            {
                "spinId": "SPIN1",
                "skuId": "CARTSKU",
                "itemName": "Butter",
                "itemVariant": "100 g",
                "quantity": 2,
                "mrp": 66,
                "discountedFinalPrice": 60,
                "isInStockAndAvailable": True,
                "maxQuantity": 3,
            }
        ],
        "billBreakdown": {
            "lineItems": [
                {"label": "Item Total", "value": "₹120.00"},
                {"label": "Small Cart Fee", "value": "₹23.60", "note": "No small cart fee on orders above ₹99"},
            ],
            "toPay": {"label": "To Pay", "value": "₹1,143.60"},
        },
    }


def test_parse_cart_reads_items_fees_and_amount_to_pay() -> None:
    cart = instamart.parse_cart(_cart_body())
    assert cart.items == (CartItem("SPIN1", "CARTSKU", "Butter", "100 g", 2, 66.0, 60.0, True, 3),)
    assert cart.bill[1] == BillLine("Small Cart Fee", "₹23.60", "No small cart fee on orders above ₹99")
    assert (cart.to_pay, cart.to_pay_amount) == ("₹1,143.60", 1143.6)


def test_parse_empty_cart() -> None:
    cart = instamart.parse_cart({"cartTotalAmount": "0", "items": [], "billBreakdown": {"lineItems": [], "toPay": {"value": "0"}}})
    assert (cart.items, cart.to_pay_amount) == ((), 0.0)


def test_unreadable_amount_fails_loudly() -> None:
    body = {"items": [], "billBreakdown": {"toPay": {"value": "free"}}}
    with pytest.raises(ValueError, match="Could not read the amount"):
        instamart.parse_cart(body)


def test_cart_update_sends_every_line_to_keep_and_skips_missing_sku() -> None:
    keep = [CartLine("A", "SKU-A", 2), CartLine("B", None, 1)]
    assert instamart.cart_update("home-1", "device-1", keep, [CartLine("C", "SKU-C", 1)]) == (
        "update_cart",
        {"selectedAddressId": "home-1", "items": [{"spinId": "A", "quantity": 2, "skuId": "SKU-A"}, {"spinId": "B", "quantity": 1}]},
    )


def test_emptying_the_cart_uses_clear_cart() -> None:
    assert instamart.cart_update("home-1", "device-1", [], [CartLine("A", "SKU-A", 1)]) == ("clear_cart", {})


def test_instamart_needs_no_session_setup_or_separate_preview() -> None:
    assert instamart.session_setup("home-1") == []
    assert instamart.preview_call("home-1") is None


def test_checkout_always_names_cash_on_delivery() -> None:
    assert instamart.checkout_args("home-1") == {"addressId": "home-1", "paymentMethod": "Cash"}


def test_checkout_message_is_passed_through_word_for_word() -> None:
    assert instamart.checkout_message({"message": "Instamart order placed successfully"}) == "Instamart order placed successfully"
    assert instamart.checkout_message({}) is None


def test_orders_args_add_cursor_only_when_given() -> None:
    assert instamart.orders_args(False, None) == {"count": 10, "activeOnly": False}
    assert instamart.orders_args(True, "c1") == {"count": 10, "activeOnly": True, "cursor": "c1"}


def test_request_arguments_match_the_instamart_tools() -> None:
    assert instamart.addresses_args(2) == {"page": 2}
    assert instamart.search_calls("a1", ["butter", "milk"]) == [
        ("search_products", {"addressId": "a1", "query": "butter"}),
        ("search_products", {"addressId": "a1", "query": "milk"}),
    ]


def test_update_reply_is_the_cart_but_clear_needs_a_fresh_read() -> None:
    assert instamart.parse_cart_reply("update_cart", _cart_body()).items[0].item_id == "SPIN1"
    assert instamart.parse_cart_reply("clear_cart", {"success": True}) is None
