import pytest

from constants import Shop, oauth_redirect_uri, parse_shop, require_env


def test_parse_shop_ignores_case_and_spaces() -> None:
    assert parse_shop("  Instamart ") is Shop.INSTAMART


def test_parse_shop_lists_valid_choices_for_unknown_shop() -> None:
    with pytest.raises(ValueError, match="Choose one of: instamart, zepto"):
        parse_shop("blinkit")


def test_require_env_names_the_missing_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CARTWISE_PUBLIC_BASE_URL")
    with pytest.raises(RuntimeError, match="CARTWISE_PUBLIC_BASE_URL"):
        require_env("CARTWISE_PUBLIC_BASE_URL")


def test_oauth_redirect_uri_uses_public_base_url() -> None:
    assert oauth_redirect_uri() == "http://localhost:8000/oauth/callback"
