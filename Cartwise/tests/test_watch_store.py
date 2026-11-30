import pytest

from constants import Shop
from toolstore_client import ToolStoreClient
from watch_store import WatchedItem, WatchStore

pytestmark = pytest.mark.anyio

ITEM = WatchedItem("w1", Shop.ZEPTO, "butter", "PV1", "SP1", "Amul Butter", "100 g", 66.0, True, 1.0, 1.0)


async def test_watch_list_round_trips_with_shop_as_text(http, identity, fake_toolstore) -> None:
    store = WatchStore(ToolStoreClient(identity, http))
    await store.save_all([ITEM])
    assert fake_toolstore.doc["watch_list"][0]["shop"] == "zepto"
    assert await store.items() == [ITEM]


async def test_saving_the_watch_list_keeps_other_data(http, identity, fake_toolstore) -> None:
    fake_toolstore.doc = {"secrets": {"x": "y"}}
    await WatchStore(ToolStoreClient(identity, http)).save_all([ITEM])
    assert fake_toolstore.doc["secrets"] == {"x": "y"}


async def test_empty_watch_list(http, identity) -> None:
    assert await WatchStore(ToolStoreClient(identity, http)).items() == []
