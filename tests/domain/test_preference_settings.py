"""偏好领域地基：词汇、主题键与设置边界。"""

from __future__ import annotations

import pytest

from yechao.domain.errors import PreferenceValidationError
from yechao.domain.preference import keywords, vocab
from yechao.domain.preference.settings import PreferenceSettings


@pytest.mark.parametrize(
    "value", ["林小满", "13800138000", "a@b.com", "12345678", "x" * 13]
)
def test_主题键拒绝个人信息与越界(value: str) -> None:
    assert not keywords.is_valid_theme_key(value, ("林小满",))


@pytest.mark.parametrize("value", ["教务通知", "二手交易", "四六级"])
def test_主题键接受合法短词(value: str) -> None:
    assert keywords.is_valid_theme_key(value)


def test_主题键失败给原因码() -> None:
    assert keywords.theme_key_error("13800138000") == "phone"
    assert keywords.theme_key_error("a@b.com") == "email"
    assert keywords.theme_key_error("12345678") == "account"


def test_设置取值范围() -> None:
    settings = PreferenceSettings(
        exploration_ratio=0.3, block_days=90, candidate_window_days=90, page_size=50
    )
    assert settings.exploration_ratio == 0.3


@pytest.mark.parametrize(
    "payload,field",
    [
        ({"exploration_ratio": 0.31}, "exploration_ratio"),
        ({"block_days": 6}, "block_days"),
        ({"candidate_window_days": 0}, "candidate_window_days"),
        ({"page_size": 51}, "page_size"),
        ({"unknown_key": 1}, "unknown_key"),
    ],
)
def test_设置越界或未知键报错(payload, field) -> None:
    with pytest.raises(PreferenceValidationError) as error:
        PreferenceSettings.from_mapping({"enabled": True, **payload})
    assert error.value.field == field or getattr(error.value, "field", "") == field


def test_设置来源判定() -> None:
    assert PreferenceSettings().source == vocab.SettingsSource.BUILTIN.value
    assert PreferenceSettings.from_mapping({"enabled": True}).source == "user"
