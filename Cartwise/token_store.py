"""Each shop's login, kept in the user's Tool Store data under ``secrets``, which the platform encrypts at rest."""

import json
import time
from dataclasses import asdict, dataclass
from typing import Any

from constants import TOKEN_REFRESH_MARGIN_SECONDS, USER_DATA_SECRETS_KEY, Shop
from toolstore_client import ToolStoreClient


@dataclass(frozen=True)
class ShopTokens:
    client_id: str
    access_token: str
    refresh_token: str | None
    expires_at: float

    def expires_soon(self, now: float) -> bool:
        return now >= self.expires_at - TOKEN_REFRESH_MARGIN_SECONDS


def _secret_name(shop: Shop) -> str:
    return f"cartwise_{shop.value}_login"


class TokenStore:
    """Tokens only ever live in ``data.secrets``; Tool Store encrypts them on save and decrypts them for this tool on read."""

    def __init__(self, toolstore: ToolStoreClient) -> None:
        self._toolstore = toolstore

    async def load(self, shop: Shop) -> ShopTokens | None:
        record = await self._record(shop)
        if record is None:
            return None
        return ShopTokens(record["client_id"], record["access_token"], record["refresh_token"], record["expires_at"])

    async def save(self, shop: Shop, tokens: ShopTokens) -> None:
        data = await self._toolstore.get_user_data()
        secrets = dict(data.get(USER_DATA_SECRETS_KEY) or {})
        previous = _parse(shop, secrets.get(_secret_name(shop))) or {}
        record = {**asdict(tokens), "connected_at": previous.get("connected_at", time.time())}
        secrets[_secret_name(shop)] = json.dumps(record)
        await self._toolstore.save_user_data({**data, USER_DATA_SECRETS_KEY: secrets})

    async def delete(self, shop: Shop) -> bool:
        data = await self._toolstore.get_user_data()
        secrets = dict(data.get(USER_DATA_SECRETS_KEY) or {})
        if secrets.pop(_secret_name(shop), None) is None:
            return False
        await self._toolstore.save_user_data({**data, USER_DATA_SECRETS_KEY: secrets})
        return True

    async def connections(self) -> dict[str, dict[str, float]]:
        """Connection times per connected shop, never the tokens."""
        secrets = await self._secrets()
        out = {}
        for shop in Shop:
            record = _parse(shop, secrets.get(_secret_name(shop)))
            if record is not None:
                out[shop.value] = {"connected_at": record["connected_at"], "expires_at": record["expires_at"]}
        return out

    async def _record(self, shop: Shop) -> dict[str, Any] | None:
        return _parse(shop, (await self._secrets()).get(_secret_name(shop)))

    async def _secrets(self) -> dict[str, Any]:
        return (await self._toolstore.get_user_data()).get(USER_DATA_SECRETS_KEY) or {}


def _parse(shop: Shop, raw: str | None) -> dict[str, Any] | None:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError as err:
        # Tool Store hands back undecryptable values unchanged, so this means its key changed.
        raise RuntimeError(f"Saved {shop.value} login can't be read anymore. Run connect_shop to log in again.") from err
