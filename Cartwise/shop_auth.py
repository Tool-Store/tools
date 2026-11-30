"""OAuth 2.1 + PKCE login against a shop's official MCP auth server: discovery, registration, tokens."""

import base64
import hashlib
import logging
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx

from constants import CLIENT_NAME, HTTP_TIMEOUT_SECONDS, PENDING_LOGIN_TTL_SECONDS, Shop, oauth_redirect_uri
from shops import adapter_for, mcp_url
from token_store import ShopTokens
from toolstore_client import UserIdentity

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AuthServer:
    authorization_endpoint: str
    token_endpoint: str
    registration_endpoint: str
    revocation_endpoint: str | None
    scopes: tuple[str, ...]


@dataclass(frozen=True)
class PendingLogin:
    shop: Shop
    identity: UserIdentity
    client_id: str
    code_verifier: str
    redirect_uri: str
    created_at: float


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def _new_pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    return verifier, challenge


def _oauth_error(resp: httpx.Response) -> str:
    try:
        return str((resp.json() or {}).get("error") or "unknown_error")
    except ValueError:
        return "unknown_error"


class ShopAuth:
    """Runs the login dance; callers decide where the resulting tokens are stored."""

    def __init__(self, http: httpx.AsyncClient, clock: Callable[[], float] = time.time) -> None:
        self._http = http
        self._clock = clock
        self._servers: dict[Shop, AuthServer] = {}
        # In memory on purpose: a login only lives for a few minutes and holds the PKCE verifier.
        self._pending: dict[str, PendingLogin] = {}

    async def start_login(self, shop: Shop, identity: UserIdentity) -> str:
        """Register Cartwise with the shop and return the login URL the user should open."""
        server = await self.auth_server(shop)
        redirect_uri = oauth_redirect_uri()
        client_id = await self._register_client(server, redirect_uri)
        verifier, challenge = _new_pkce_pair()
        state = secrets.token_urlsafe(32)
        self._drop_expired_logins()
        self._pending[state] = PendingLogin(shop, identity, client_id, verifier, redirect_uri, self._clock())
        query = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
            "scope": " ".join(server.scopes),
        }
        return f"{server.authorization_endpoint}?{urlencode(query)}"

    def take_pending_login(self, state: str) -> PendingLogin:
        """Claim a login by its state value; each state works once and only before it expires."""
        self._drop_expired_logins()
        login = self._pending.pop(state, None)
        if login is None:
            raise ValueError("This login link has expired or was already used.")
        return login

    async def exchange_code(self, login: PendingLogin, code: str) -> ShopTokens:
        server = await self.auth_server(login.shop)
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": login.code_verifier,
            "redirect_uri": login.redirect_uri,
            "client_id": login.client_id,
        }
        return await self._request_tokens(server, form, login.client_id, previous_refresh=None)

    async def refresh(self, shop: Shop, tokens: ShopTokens) -> ShopTokens:
        if not tokens.refresh_token:
            raise RuntimeError(f"{shop.value} login has expired. Run connect_shop to log in again.")
        server = await self.auth_server(shop)
        form = {"grant_type": "refresh_token", "refresh_token": tokens.refresh_token, "client_id": tokens.client_id}
        return await self._request_tokens(server, form, tokens.client_id, previous_refresh=tokens.refresh_token)

    async def revoke(self, shop: Shop, tokens: ShopTokens) -> bool:
        """End the session on the shop's side. Returns False if the shop offers no way to do that."""
        logout_path = adapter_for(shop).LOGOUT_PATH
        if logout_path:
            url = _origin(mcp_url(shop)) + logout_path
            resp = await self._http.post(url, headers={"Authorization": f"Bearer {tokens.access_token}"}, timeout=HTTP_TIMEOUT_SECONDS)
        else:
            server = await self.auth_server(shop)
            if not server.revocation_endpoint:
                return False
            form = {"token": tokens.refresh_token or tokens.access_token, "client_id": tokens.client_id}
            resp = await self._http.post(server.revocation_endpoint, data=form, timeout=HTTP_TIMEOUT_SECONDS)
        if resp.is_error:
            logger.warning("Shop logout failed", extra={"shop": shop.value, "status_code": resp.status_code})
            raise RuntimeError(f"{shop.value} did not confirm the logout (HTTP {resp.status_code}).")
        return True

    async def auth_server(self, shop: Shop) -> AuthServer:
        if shop not in self._servers:
            self._servers[shop] = await self._discover(shop)
        return self._servers[shop]

    async def _discover(self, shop: Shop) -> AuthServer:
        resource = await self._get_json(_origin(mcp_url(shop)) + "/.well-known/oauth-protected-resource")
        issuer = urlsplit(resource["authorization_servers"][0])
        meta = await self._get_json(f"{issuer.scheme}://{issuer.netloc}/.well-known/oauth-authorization-server{issuer.path.rstrip('/')}")
        return AuthServer(
            authorization_endpoint=meta["authorization_endpoint"],
            token_endpoint=meta["token_endpoint"],
            registration_endpoint=meta["registration_endpoint"],
            revocation_endpoint=meta.get("revocation_endpoint"),
            scopes=tuple(resource.get("scopes_supported") or meta.get("scopes_supported") or ()),
        )

    async def _register_client(self, server: AuthServer, redirect_uri: str) -> str:
        payload = {
            "client_name": CLIENT_NAME,
            "redirect_uris": [redirect_uri],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        }
        resp = await self._http.post(server.registration_endpoint, json=payload, timeout=HTTP_TIMEOUT_SECONDS)
        if resp.is_error:
            logger.error("Client registration failed", extra={"status_code": resp.status_code})
            raise RuntimeError(f"The shop refused Cartwise's login registration ({_oauth_error(resp)}).")
        return resp.json()["client_id"]

    async def _request_tokens(self, server: AuthServer, form: dict[str, str], client_id: str, previous_refresh: str | None) -> ShopTokens:
        resp = await self._http.post(server.token_endpoint, data=form, timeout=HTTP_TIMEOUT_SECONDS)
        if resp.is_error:
            logger.warning("Token request failed", extra={"status_code": resp.status_code, "grant": form["grant_type"]})
            raise RuntimeError(f"Login with the shop failed ({_oauth_error(resp)}). Run connect_shop to log in again.")
        body = resp.json()
        return ShopTokens(
            client_id=client_id,
            access_token=body["access_token"],
            # Refresh tokens rotate; keep the old one only if the shop didn't send a new one.
            refresh_token=body.get("refresh_token") or previous_refresh,
            expires_at=self._clock() + float(body.get("expires_in") or 0),
        )

    async def _get_json(self, url: str) -> dict[str, Any]:
        resp = await self._http.get(url, timeout=HTTP_TIMEOUT_SECONDS)
        if resp.is_error:
            logger.error("OAuth discovery failed", extra={"url": url, "status_code": resp.status_code})
            raise RuntimeError(f"Could not reach the shop's login service (HTTP {resp.status_code}). Try again shortly.")
        return resp.json()

    def _drop_expired_logins(self) -> None:
        cutoff = self._clock() - PENDING_LOGIN_TTL_SECONDS
        for state in [s for s, login in self._pending.items() if login.created_at < cutoff]:
            del self._pending[state]
