import pytest

from constants import Shop
from shops import adapter_for, instamart, mcp_url, zepto


def test_each_shop_has_an_adapter() -> None:
    assert adapter_for(Shop.INSTAMART) is instamart
    assert adapter_for(Shop.ZEPTO) is zepto


def test_mcp_url_comes_from_env_without_trailing_slash(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CARTWISE_INSTAMART_MCP_URL", "https://mcp.swiggy.test/im/")
    assert mcp_url(Shop.INSTAMART) == "https://mcp.swiggy.test/im"


def test_mcp_url_fails_fast_when_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CARTWISE_INSTAMART_MCP_URL")
    with pytest.raises(RuntimeError, match="CARTWISE_INSTAMART_MCP_URL"):
        mcp_url(Shop.INSTAMART)
