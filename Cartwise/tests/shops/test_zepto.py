import pytest

from catalog import Address, BillLine, CartItem, CartLine, Variant
from shops import zepto


def _product(**overrides) -> dict:
    product = {
        "productVariantId": "PV1",
        "storeProductId": "SP1",
        "name": "Amul Salted Butter",
        "price": 6600,
        "mrp": 7000,
        "packSize": "1 pack (100 g)",
        "availableQuantity": 3,
    }
    return {**product, **overrides}


def _preview(**overrides) -> dict:
    body = {
        "isPreview": True,
        "items": [{"name": "Amul Salted Butter", "price": 6600, "productVariantId": "PV1", "storeProductId": "SP1", "quantity": 1}],
        "toPay": "₹105",
        "toPayAmount": 10500,
        "deliverable": True,
        "subTotal": 6600,
        "deliveryFee": 3000,
        "packagingFee": 900,
        "taxes": None,
        "discount": 0,
        "deliveryFeeMessage": "Add products worth ₹83 to get free delivery",
    }
    return {**body, **overrides}


def test_addresses_come_in_one_reply() -> None:
    body = {"addresses": [{"id": "a1", "label": "Other", "addressLine": "Sughad"}, {"id": "a2", "label": "", "addressLine": "Work"}]}
    assert zepto.parse_addresses(body) == ([Address("a1", "Other", "Sughad"), Address("a2", "Saved address", "Work")], False)
    assert zepto.addresses_args(3) == {}


def test_each_session_selects_the_chosen_address_first() -> None:
    assert zepto.session_setup("a1") == [("select_saved_address", {"addressId": "a1"})]


def test_search_converts_paise_and_keeps_both_ids() -> None:
    result = zepto.parse_searches(["butter"], [{"sections": [{"query": "butter", "products": [_product()]}]}])[0]
    assert result.similar_products == ()
    assert result.products[0].variants == (Variant("PV1", "SP1", "1 pack (100 g)", 70.0, 66.0, "", True, 3),)


def test_unavailable_products_are_out_of_stock() -> None:
    body = {"sections": [{"query": "butter", "products": [_product(availableQuantity=0)]}]}
    variant = zepto.parse_searches(["butter"], [body])[0].products[0].variants[0]
    assert variant.in_stock is False


def test_cart_update_sends_changes_with_removals_as_zero_and_the_device_key() -> None:
    tool, arguments = zepto.cart_update("a1", "cartwise-abc", [CartLine("PV1", "SP1", 2)], [CartLine("PV2", "SP2", 1)])
    assert tool == "update_cart"
    assert arguments == {
        "deviceId": "cartwise-abc",
        "cartItems": [
            {"productVariantId": "PV1", "storeProductId": "SP1", "quantity": 2},
            {"productVariantId": "PV2", "storeProductId": "SP2", "quantity": 0},
        ],
    }


def test_cart_changes_need_the_store_product_id() -> None:
    with pytest.raises(ValueError, match="sku_id"):
        zepto.cart_update("a1", "cartwise-abc", [CartLine("PV1", None, 1)], [])


def test_cart_shows_the_item_total_and_points_to_preview_for_fees() -> None:
    cart = zepto.parse_cart({"items": [_product(quantity=2)], "isEmpty": False})
    assert cart.items == (CartItem("PV1", "SP1", "Amul Salted Butter", "1 pack (100 g)", 2, 70.0, 66.0, True, 3),)
    assert (cart.to_pay, cart.to_pay_amount) == ("₹132", 132.0)
    assert "preview_order" in cart.bill[0].note


def test_preview_call_never_confirms_the_order() -> None:
    tool, arguments = zepto.preview_call("a1")
    assert tool == "create_order"
    assert arguments["confirmOrder"] is False


def test_preview_reads_the_full_bill() -> None:
    cart = zepto.parse_preview(_preview())
    assert (cart.to_pay, cart.to_pay_amount) == ("₹105", 105.0)
    assert cart.bill == (
        BillLine("Item total", "₹66", None),
        BillLine("Delivery fee", "₹30", "Add products worth ₹83 to get free delivery"),
        BillLine("Packaging fee", "₹9", None),
    )
    assert cart.items[0].in_stock is True


def test_undeliverable_preview_marks_items_unavailable() -> None:
    assert zepto.parse_preview(_preview(deliverable=False)).items[0].in_stock is False


def test_a_reply_that_is_not_a_preview_is_refused() -> None:
    with pytest.raises(ValueError, match="did not return an order preview"):
        zepto.parse_preview(_preview(isPreview=False))


def test_checkout_confirms_the_cash_on_delivery_order() -> None:
    assert zepto.checkout_args("a1") == {"confirmOrder": True, "userAddressId": "a1"}
    assert zepto.checkout_message({"summary": "Order placed"}) == "Order placed"


def test_orders_page_by_number() -> None:
    assert zepto.orders_args(False, None) == {"limit": 10, "pageNumber": 1}
    assert zepto.orders_args(True, "2") == {"limit": 10, "pageNumber": 2}
    with pytest.raises(ValueError, match="page number"):
        zepto.orders_args(False, "next-abc")


def test_bulk_search_is_one_call_for_all_queries() -> None:
    assert zepto.search_calls("a1", ["butter", "bread"]) == [("search_multiple_products", {"queries": ["butter", "bread"]})]


def test_bulk_results_are_matched_to_each_query_and_missing_ones_are_empty() -> None:
    body = {
        "sections": [{"query": "Bread ", "products": [_product(productVariantId="PV9")]}, {"query": "butter", "products": [_product()]}]
    }
    results = zepto.parse_searches(["butter", "bread", "jam"], [body])
    assert [r.products[0].product_id if r.products else None for r in results] == ["PV1", "PV9", None]


def test_cart_update_reply_needs_a_fresh_read_for_names_and_prices() -> None:
    echoed = {"items": [{"productVariantId": "PV1", "storeProductId": "SP1", "quantity": 1}]}
    assert zepto.parse_cart_reply("update_cart", echoed) is None
