import pytest

from catalog import Address, ChosenAddress
from constants import Shop
from settings_store import SettingsStore
from toolstore_client import ToolStoreClient

pytestmark = pytest.mark.anyio


@pytest.fixture
def settings(http, identity) -> SettingsStore:
    return SettingsStore(ToolStoreClient(identity, http))


async def test_no_address_until_one_is_chosen(settings) -> None:
    assert await settings.delivery_address(Shop.INSTAMART) is None


async def test_require_delivery_address_explains_what_to_do(settings) -> None:
    with pytest.raises(RuntimeError, match="list_addresses, then set_delivery_address"):
        await settings.require_delivery_address(Shop.INSTAMART)


async def test_chosen_address_is_remembered(settings) -> None:
    await settings.save_delivery_address(Shop.INSTAMART, Address("a1", "Home", "Street 1"))
    assert await settings.delivery_address(Shop.INSTAMART) == ChosenAddress("a1", "Home")


async def test_street_line_is_never_stored(settings, fake_toolstore) -> None:
    await settings.save_delivery_address(Shop.INSTAMART, Address("a1", "Home", "12 Secret Street"))
    assert fake_toolstore.doc["delivery_addresses"]["instamart"] == {"id": "a1", "label": "Home"}


async def test_addresses_saved_with_a_street_line_still_load(settings, fake_toolstore) -> None:
    fake_toolstore.doc = {"delivery_addresses": {"instamart": {"id": "a1", "label": "Home", "line": "Old street"}}}
    assert await settings.delivery_address(Shop.INSTAMART) == ChosenAddress("a1", "Home")


async def test_max_order_value_is_off_until_the_user_sets_it(settings) -> None:
    assert await settings.max_order_value() is None
    await settings.save_max_order_value(2000.0)
    assert await settings.max_order_value() == 2000.0
    await settings.save_max_order_value(None)
    assert await settings.max_order_value() is None


async def test_saving_an_address_keeps_saved_logins(settings, fake_toolstore) -> None:
    fake_toolstore.doc = {"shops": {"instamart": {"tokens": "x"}}}
    await settings.save_delivery_address(Shop.INSTAMART, Address("a1", "Home", "Street 1"))
    assert fake_toolstore.doc["shops"] == {"instamart": {"tokens": "x"}}
