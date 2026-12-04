import pytest

from constants import require_env


def test_require_env_returns_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHOTOREADY_TEST_SETTING", "  value ")

    assert require_env("PHOTOREADY_TEST_SETTING") == "value"


def test_require_env_names_missing_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PHOTOREADY_TEST_SETTING", raising=False)

    with pytest.raises(RuntimeError, match="PHOTOREADY_TEST_SETTING"):
        require_env("PHOTOREADY_TEST_SETTING")
