from urllib.parse import parse_qs, urlsplit

import pytest

from constants import PENDING_LOGIN_TTL_SECONDS, Shop
from shop_auth import ShopAuth
from token_store import ShopTokens

pytestmark = pytest.mark.anyio


@pytest.fixture
def auth(http, clock) -> ShopAuth:
    return ShopAuth(http, clock=clock)


def _query(url: str) -> dict[str, str]:
    return {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()}


async def test_login_url_uses_pkce_and_the_registered_client(auth, identity, fake_shop) -> None:
    url = await auth.start_login(Shop.INSTAMART, identity)
    query = _query(url)
    assert url.startswith("https://mcp.swiggy.test/auth/authorize?")
    assert query["client_id"] == "client-1"
    assert query["code_challenge_method"] == "S256"
    assert query["redirect_uri"] == "http://localhost:8000/oauth/callback"
    assert query["scope"] == "mcp:tools"
    assert fake_shop.registrations[0]["redirect_uris"] == ["http://localhost:8000/oauth/callback"]


async def test_discovery_runs_once_per_shop(auth, identity, fake_shop) -> None:
    await auth.start_login(Shop.INSTAMART, identity)
    await auth.start_login(Shop.INSTAMART, identity)
    assert fake_shop.discovery_calls == 1


async def test_pending_login_can_only_be_used_once(auth, identity) -> None:
    state = _query(await auth.start_login(Shop.INSTAMART, identity))["state"]
    assert auth.take_pending_login(state).identity == identity
    with pytest.raises(ValueError, match="expired or was already used"):
        auth.take_pending_login(state)


async def test_pending_login_expires(auth, identity, clock) -> None:
    state = _query(await auth.start_login(Shop.INSTAMART, identity))["state"]
    clock.now += PENDING_LOGIN_TTL_SECONDS + 1
    with pytest.raises(ValueError):
        auth.take_pending_login(state)


async def test_code_exchange_sends_the_verifier_and_sets_expiry(auth, identity, fake_shop, clock) -> None:
    state = _query(await auth.start_login(Shop.INSTAMART, identity))["state"]
    login = auth.take_pending_login(state)
    tokens = await auth.exchange_code(login, "code-1")
    form = fake_shop.token_forms[0]
    assert form["grant_type"] == "authorization_code"
    assert form["code_verifier"] == login.code_verifier
    assert tokens == ShopTokens("client-1", "acc-1", "ref-1", clock.now + 3600)


async def test_refresh_keeps_old_refresh_token_if_none_returned(auth, fake_shop) -> None:
    fake_shop.next_tokens = {"access_token": "acc-2", "expires_in": 60}
    old = ShopTokens("client-1", "acc-1", "ref-1", 0.0)
    fresh = await auth.refresh(Shop.INSTAMART, old)
    assert (fresh.access_token, fresh.refresh_token) == ("acc-2", "ref-1")
    assert fake_shop.token_forms[0]["grant_type"] == "refresh_token"


async def test_refresh_without_refresh_token_asks_for_new_login(auth) -> None:
    with pytest.raises(RuntimeError, match="connect_shop"):
        await auth.refresh(Shop.INSTAMART, ShopTokens("client-1", "acc-1", None, 0.0))


async def test_token_errors_surface_the_oauth_error_code(auth, fake_shop) -> None:
    fake_shop.token_status = 400
    with pytest.raises(RuntimeError, match="invalid_grant"):
        await auth.refresh(Shop.INSTAMART, ShopTokens("client-1", "acc-1", "ref-1", 0.0))


async def test_instamart_logout_uses_bearer_token(auth, fake_shop) -> None:
    assert await auth.revoke(Shop.INSTAMART, ShopTokens("client-1", "acc-1", "ref-1", 0.0)) is True
    assert fake_shop.logout_headers == ["Bearer acc-1"]


async def test_failed_logout_raises(auth, fake_shop) -> None:
    fake_shop.logout_status = 500
    with pytest.raises(RuntimeError, match="HTTP 500"):
        await auth.revoke(Shop.INSTAMART, ShopTokens("client-1", "acc-1", "ref-1", 0.0))
