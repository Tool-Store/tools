"""One adapter module per shop; each knows its shop's MCP tool names and response shapes."""

from types import ModuleType

from constants import Shop, require_env
from shops import instamart, zepto

_ADAPTERS: dict[Shop, ModuleType] = {Shop.INSTAMART: instamart, Shop.ZEPTO: zepto}


def adapter_for(shop: Shop) -> ModuleType:
    return _ADAPTERS[shop]


def mcp_url(shop: Shop) -> str:
    return require_env(adapter_for(shop).MCP_URL_ENV).rstrip("/")
