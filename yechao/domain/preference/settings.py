"""偏好设置值对象 —— 全部取值范围在此校验。

设置存在 `config/preference.toml`（用户可读可改、随配置包导出）。因为文件
可被手改，读取与写入两侧都必须过这里；只在 HTTP 层校验会留下一条“文件
合法但语义越界”的路。
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from yechao.domain.errors import PreferenceValidationError
from yechao.domain.preference import vocab

DEFAULT_EXPLORATION_RATIO = 0.1
DEFAULT_BLOCK_DAYS = 30
DEFAULT_CANDIDATE_WINDOW_DAYS = 14
DEFAULT_PAGE_SIZE = 20

SETTING_FIELDS: frozenset[str] = frozenset(
    {
        "enabled",
        "exploration_ratio",
        "block_days",
        "candidate_window_days",
        "page_size",
        "paused_until",
        "accepted_privacy_version",
        "model_analysis",
        "model_endpoint_class",
        "model_confirmed_at",
        "source",
    }
)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass(frozen=True)
class PreferenceSettings:
    enabled: bool = True
    exploration_ratio: float = DEFAULT_EXPLORATION_RATIO
    block_days: int = DEFAULT_BLOCK_DAYS
    candidate_window_days: int = DEFAULT_CANDIDATE_WINDOW_DAYS
    page_size: int = DEFAULT_PAGE_SIZE
    #: 0 = 没有暂停。暂停接口只写未来时刻。
    paused_until: int = 0
    accepted_privacy_version: str = ""
    model_analysis: bool = False
    model_endpoint_class: str = ""
    model_confirmed_at: int | None = None
    source: str = vocab.SettingsSource.BUILTIN.value

    def __post_init__(self) -> None:
        if not isinstance(self.enabled, bool):
            raise PreferenceValidationError(
                "enabled 只能是 true / false",
                field="enabled",
                allowed_range="true | false",
            )
        if not isinstance(self.model_analysis, bool):
            raise PreferenceValidationError(
                "model_analysis 只能是 true / false",
                field="model_analysis",
                allowed_range="true | false",
            )
        if not isinstance(self.exploration_ratio, (int, float)) or isinstance(
            self.exploration_ratio, bool
        ):
            raise PreferenceValidationError(
                "exploration_ratio 必须是数字",
                field="exploration_ratio",
                allowed_range="0 ~ 0.3",
            )
        if not 0 <= float(self.exploration_ratio) <= 0.3:
            raise PreferenceValidationError(
                f"exploration_ratio={self.exploration_ratio!r} 越界",
                field="exploration_ratio",
                allowed_range="0 ~ 0.3",
            )
        if not _is_int(self.block_days) or not 7 <= self.block_days <= 90:
            raise PreferenceValidationError(
                f"block_days={self.block_days!r} 越界",
                field="block_days",
                allowed_range="7 ~ 90 天",
            )
        if not _is_int(self.candidate_window_days) or not (
            1 <= self.candidate_window_days <= 90
        ):
            raise PreferenceValidationError(
                f"candidate_window_days={self.candidate_window_days!r} 越界",
                field="candidate_window_days",
                allowed_range="1 ~ 90 天",
            )
        if not _is_int(self.page_size) or not 1 <= self.page_size <= 50:
            raise PreferenceValidationError(
                f"page_size={self.page_size!r} 越界",
                field="page_size",
                allowed_range="1 ~ 50",
            )
        if not _is_int(self.paused_until) or self.paused_until < 0:
            raise PreferenceValidationError(
                "paused_until 必须是 0 或有效的未来时刻",
                field="paused_until",
                allowed_range="0 或未来的 Unix 秒",
            )
        if self.source not in tuple(x.value for x in vocab.SettingsSource):
            raise PreferenceValidationError(
                f"source={self.source!r} 不认识",
                field="source",
                allowed_range="builtin / user / imported",
            )
        if self.model_endpoint_class and self.model_endpoint_class not in tuple(
            x.value for x in vocab.EndpointClass
        ):
            raise PreferenceValidationError(
                f"model_endpoint_class={self.model_endpoint_class!r} 不认识",
                field="model_endpoint_class",
                allowed_range="local / cloud / 空串",
            )

    @classmethod
    def from_mapping(
        cls, data: Any, *, source: str | None = None
    ) -> "PreferenceSettings":
        """从 TOML 映射构造；未知键必须报错。"""
        if not isinstance(data, dict):
            raise PreferenceValidationError("偏好设置必须是一张表")
        unknown = set(data) - SETTING_FIELDS
        if unknown:
            key = sorted(unknown)[0]
            raise PreferenceValidationError(
                f"无法识别的偏好设置键：{key}",
                field=key,
                allowed_range="已知设置键：" + "、".join(sorted(SETTING_FIELDS)),
            )

        def pick(name: str, default: Any) -> Any:
            return data.get(name, default)

        effective_source = source or str(
            pick("source", vocab.SettingsSource.USER.value)
        )
        return cls(
            enabled=pick("enabled", True),
            exploration_ratio=pick("exploration_ratio", DEFAULT_EXPLORATION_RATIO),
            block_days=pick("block_days", DEFAULT_BLOCK_DAYS),
            candidate_window_days=pick(
                "candidate_window_days", DEFAULT_CANDIDATE_WINDOW_DAYS
            ),
            page_size=pick("page_size", DEFAULT_PAGE_SIZE),
            paused_until=pick("paused_until", 0),
            accepted_privacy_version=str(pick("accepted_privacy_version", "")),
            model_analysis=pick("model_analysis", False),
            model_endpoint_class=str(pick("model_endpoint_class", "")),
            model_confirmed_at=(
                None
                if pick("model_confirmed_at", None) in (None, "")
                else int(pick("model_confirmed_at", 0))
            ),
            source=effective_source,
        )

    def with_updates(self, **changes: Any) -> "PreferenceSettings":
        return replace(self, **changes)

    def to_mapping(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "exploration_ratio": float(self.exploration_ratio),
            "block_days": int(self.block_days),
            "candidate_window_days": int(self.candidate_window_days),
            "page_size": int(self.page_size),
            "paused_until": int(self.paused_until),
            "accepted_privacy_version": self.accepted_privacy_version,
            "model_analysis": self.model_analysis,
            "model_endpoint_class": self.model_endpoint_class,
            "model_confirmed_at": self.model_confirmed_at,
            "source": self.source,
        }


__all__ = ["PreferenceSettings"]
