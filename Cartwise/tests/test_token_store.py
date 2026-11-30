import json

import pytest

from constants import Shop
from token_store import ShopTokens, TokenStore
from toolstore_client import ToolStoreClient

pytestmark = pytest.mark.anyio

TOKENS = ShopTokens(client_id="client-1", access_token="acc-secret", refresh_token="ref-secret", expires_at=2000.0)


@pytest.fixture
def store(http, identity) -> TokenStore:
    return TokenStore(ToolStoreClient(identity, http))


async def test_saved_tokens_load_back_unchanged(store) -> None:
    await store.save(Shop.INSTAMART, TOKENS)
    assert await store.load(Shop.INSTAMART) == TOKENS


async def test_tokens_are_only_stored_under_secrets(store, fake_toolstore) -> None:
    await store.save(Shop.INSTAMART, TOKENS)
    outside_secrets = json.dumps({key: value for key, value in fake_toolstore.doc.items() if key != "secrets"})
    assert "acc-secret" not in outside_secrets
    assert "acc-secret" in fake_toolstore.doc["secrets"]["cartwise_instamart_login"]


async def test_save_keeps_other_data_and_first_connected_time(store, fake_toolstore) -> None:
    fake_toolstore.doc = {"max_order_value": 2000, "secrets": {"OTHER_KEY": "x"}}
    await store.save(Shop.INSTAMART, TOKENS)
    first_connected = (await store.connections())["instamart"]["connected_at"]
    await store.save(Shop.INSTAMART, ShopTokens("client-1", "acc-2", "ref-2", 3000.0))
    assert fake_toolstore.doc["max_order_value"] == 2000
    assert fake_toolstore.doc["secrets"]["OTHER_KEY"] == "x"
    assert (await store.connections())["instamart"] == {"connected_at": first_connected, "expires_at": 3000.0}


async def test_delete_reports_whether_anything_was_removed(store) -> None:
    await store.save(Shop.INSTAMART, TOKENS)
    assert await store.delete(Shop.INSTAMART) is True
    assert await store.delete(Shop.INSTAMART) is False
    assert await store.load(Shop.INSTAMART) is None


async def test_connections_lists_times_without_tokens(store) -> None:
    await store.save(Shop.INSTAMART, TOKENS)
    connections = await store.connections()
    assert set(connections) == {"instamart"}
    assert set(connections["instamart"]) == {"connected_at", "expires_at"}


async def test_a_login_the_platform_cannot_decrypt_asks_for_a_new_login(store, fake_toolstore) -> None:
    fake_toolstore.doc = {"secrets": {"cartwise_instamart_login": "gAAAAB-still-ciphertext"}}
    with pytest.raises(RuntimeError, match="connect_shop"):
        await store.load(Shop.INSTAMART)


def test_expires_soon_uses_the_refresh_margin() -> None:
    assert TOKENS.expires_soon(now=1900.0) is True
    assert TOKENS.expires_soon(now=1800.0) is False
