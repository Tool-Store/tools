"""Shop connection lifecycle: start and finish login, keep tokens fresh, disconnect, report status."""

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import anyio
import httpx

from constants import PENDING_LOGIN_TTL_SECONDS, Shop
from shop_auth import ShopAuth
from token_store import ShopTokens, TokenStore
from toolstore_client import ToolStoreClient, UserIdentity

logger = logging.getLogger(__name__)


def _iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, tz=UTC).isoformat(timespec="seconds")


async def _load(store: TokenStore, shop: Shop) -> ShopTokens:
    tokens = await store.load(shop)
    if tokens is None:
        raise RuntimeError(f"{shop.value} is not connected. Run connect_shop with shop='{shop.value}' first.")
    return tokens


class ShopSessions:
    def __init__(self, auth: ShopAuth, http: httpx.AsyncClient, clock: Callable[[], float] = time.time) -> None:
        self._auth = auth
        self._http = http
        self._clock = clock
        self._refresh_locks: dict[tuple[str, Shop], anyio.Lock] = {}

    def _store(self, identity: UserIdentity) -> TokenStore:
        return TokenStore(ToolStoreClient(identity, self._http))

    async def connect(self, shop: Shop, identity: UserIdentity) -> dict[str, Any]:
        login_url = await self._auth.start_login(shop, identity)
        return {
            "shop": shop.value,
            "login_url": login_url,
            "link_valid_minutes": PENDING_LOGIN_TTL_SECONDS // 60,
            "next_step": "Open the link, log in with your phone number and OTP, then come back and check connection_status.",
        }

    async def finish_login(self, state: str, code: str) -> Shop:
        """Called from the OAuth callback once the user has logged in on the shop's page."""
        login = self._auth.take_pending_login(state)
        tokens = await self._auth.exchange_code(login, code)
        await self._store(login.identity).save(login.shop, tokens)
        logger.info("Shop connected", extra={"shop": login.shop.value})
        return login.shop

    async def access_token(self, shop: Shop, identity: UserIdentity, force_refresh: bool = False) -> str:
        """A usable access token, refreshed and re-saved if it is about to expire or the shop just rejected it."""
        store = self._store(identity)
        tokens = await _load(store, shop)
        if not force_refresh and not tokens.expires_soon(self._clock()):
            return tokens.access_token
        # Refresh tokens rotate, so parallel calls refresh one at a time, each from the newest saved login.
        async with self._refresh_locks.setdefault((identity.user_id, shop), anyio.Lock()):
            tokens = await _load(store, shop)
            if not force_refresh and not tokens.expires_soon(self._clock()):
                return tokens.access_token
            tokens = await self._auth.refresh(shop, tokens)
            await store.save(shop, tokens)
        return tokens.access_token

    async def disconnect(self, shop: Shop, identity: UserIdentity) -> dict[str, Any]:
        store = self._store(identity)
        tokens = await store.load(shop)
        if tokens is None:
            return {"shop": shop.value, "disconnected": False, "reason": "This shop was not connected."}
        shop_logout = await self._try_revoke(shop, tokens)
        await store.delete(shop)
        return {"shop": shop.value, "disconnected": True, "saved_login_deleted": True, "shop_logout": shop_logout}

    async def _try_revoke(self, shop: Shop, tokens: ShopTokens) -> str:
        # The local copy is deleted either way; the result says whether the shop also ended the session.
        try:
            revoked = await self._auth.revoke(shop, tokens)
        except RuntimeError as err:
            return f"failed: {err}"
        except httpx.HTTPError as err:
            logger.warning("Shop logout not reached", extra={"shop": shop.value, "error_type": type(err).__name__})
            return f"failed: could not reach {shop.value} ({type(err).__name__})"
        return "done" if revoked else "not supported by this shop"

    async def status(self, identity: UserIdentity) -> dict[str, Any]:
        connections = await self._store(identity).connections()
        shops = {}
        for shop in Shop:
            record = connections.get(shop.value)
            shops[shop.value] = (
                {"connected": True, "connected_at": _iso(record["connected_at"]), "login_expires_at": _iso(record["expires_at"])}
                if record
                else {"connected": False}
            )
        return {"shops": shops}
