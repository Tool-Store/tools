from urllib.parse import parse_qs, urlsplit

import anyio
import httpx

import pytest

from constants import Shop
from shop_auth import ShopAuth
from shop_sessions import ShopSessions
from token_store import ShopTokens, TokenStore
from toolstore_client import ToolStoreClient

pytestmark = pytest.mark.anyio


@pytest.fixture
def sessions(http, clock) -> ShopSessions:
    return ShopSessions(ShopAuth(http, clock=clock), http, clock=clock)


async def _connect(sessions: ShopSessions, identity) -> None:
    result = await sessions.connect(Shop.INSTAMART, identity)
    state = parse_qs(urlsplit(result["login_url"]).query)["state"][0]
    assert await sessions.finish_login(state, "code-1") is Shop.INSTAMART


async def test_connect_then_status_shows_the_shop_as_connected(sessions, identity) -> None:
    await _connect(sessions, identity)
    shops = (await sessions.status(identity))["shops"]
    assert shops["instamart"]["connected"] is True


async def test_access_token_requires_a_connection(sessions, identity) -> None:
    with pytest.raises(RuntimeError, match="not connected"):
        await sessions.access_token(Shop.INSTAMART, identity)


async def test_access_token_refreshes_and_saves_when_about_to_expire(sessions, identity, fake_shop, clock, http) -> None:
    await _connect(sessions, identity)
    clock.now += 3600
    fake_shop.next_tokens = {"access_token": "acc-2", "refresh_token": "ref-2", "expires_in": 3600}
    assert await sessions.access_token(Shop.INSTAMART, identity) == "acc-2"
    saved = await TokenStore(ToolStoreClient(identity, http)).load(Shop.INSTAMART)
    assert saved == ShopTokens("client-1", "acc-2", "ref-2", clock.now + 3600)


async def test_fresh_token_is_returned_without_refresh(sessions, identity, fake_shop) -> None:
    await _connect(sessions, identity)
    assert await sessions.access_token(Shop.INSTAMART, identity) == "acc-1"
    assert len(fake_shop.token_forms) == 1


async def test_disconnect_logs_out_and_deletes_saved_login(sessions, identity, fake_shop) -> None:
    await _connect(sessions, identity)
    result = await sessions.disconnect(Shop.INSTAMART, identity)
    assert result["shop_logout"] == "done"
    assert fake_shop.logout_headers == ["Bearer acc-1"]
    assert (await sessions.status(identity))["shops"]["instamart"] == {"connected": False}


async def test_disconnect_still_deletes_when_shop_logout_fails(sessions, identity, fake_shop) -> None:
    await _connect(sessions, identity)
    fake_shop.logout_status = 503
    result = await sessions.disconnect(Shop.INSTAMART, identity)
    assert result["saved_login_deleted"] is True
    assert result["shop_logout"].startswith("failed:")


async def test_disconnect_when_not_connected_says_so(sessions, identity) -> None:
    result = await sessions.disconnect(Shop.INSTAMART, identity)
    assert result["disconnected"] is False


def _rotating_refresh(fake_shop) -> set[str]:
    """Make the fake shop accept each refresh token once (rotation); returns the refresh tokens used."""
    used: set[str] = set()
    original = fake_shop._token

    def token(request):
        form = dict(httpx.QueryParams(request.content.decode()))
        if form["grant_type"] == "refresh_token":
            if form["refresh_token"] in used:
                return httpx.Response(400, json={"error": "invalid_grant"})
            used.add(form["refresh_token"])
            number = len(used) + 1
            fake_shop.next_tokens = {"access_token": f"acc-{number}", "refresh_token": f"ref-{number}", "expires_in": 3600}
        return original(request)

    fake_shop._token = token
    return used


def _slow_refresh(sessions) -> None:
    """Give the token request some network latency, so parallel calls really overlap."""
    real_refresh = sessions._auth.refresh

    async def slow_refresh(shop, tokens):
        await anyio.sleep(0.05)
        return await real_refresh(shop, tokens)

    sessions._auth.refresh = slow_refresh


async def _parallel_access_tokens(sessions, identity, force_refresh: bool) -> list[str]:
    tokens: list[str] = []

    async def call() -> None:
        tokens.append(await sessions.access_token(Shop.INSTAMART, identity, force_refresh=force_refresh))

    async with anyio.create_task_group() as tasks:
        tasks.start_soon(call)
        tasks.start_soon(call)
    return tokens


async def test_parallel_calls_near_expiry_refresh_the_login_once(sessions, identity, fake_shop, clock) -> None:
    await _connect(sessions, identity)
    clock.now += 3600
    used = _rotating_refresh(fake_shop)
    _slow_refresh(sessions)
    assert await _parallel_access_tokens(sessions, identity, force_refresh=False) == ["acc-2", "acc-2"]
    assert used == {"ref-1"}


async def test_parallel_forced_refreshes_never_reuse_a_refresh_token(sessions, identity, fake_shop) -> None:
    await _connect(sessions, identity)
    used = _rotating_refresh(fake_shop)
    _slow_refresh(sessions)
    tokens = await _parallel_access_tokens(sessions, identity, force_refresh=True)
    # Each forced refresh takes the newest saved login, so the second one uses ref-2, not ref-1 again.
    assert tokens == ["acc-2", "acc-3"]
    assert used == {"ref-1", "ref-2"}


async def test_disconnect_still_deletes_when_the_network_drops_during_logout(sessions, identity, fake_shop, http) -> None:
    await _connect(sessions, identity)
    original = fake_shop.handle

    def offline_logout(request):
        if request.url.path == "/auth/logout":
            raise httpx.ConnectError("network down", request=request)
        return original(request)

    fake_shop.handle = offline_logout
    result = await sessions.disconnect(Shop.INSTAMART, identity)
    assert result["saved_login_deleted"] is True
    assert result["shop_logout"].startswith("failed:")
    assert await TokenStore(ToolStoreClient(identity, http)).load(Shop.INSTAMART) is None
