"""边界词汇 —— 唯一声明处。

维度、权重档位、置信度、信号类型、来源界面、证据类、匹配档位、画像状态、
理由码、降级码、设置来源与端点类别都是**闭集**。未知值必须让调用方失败，
不能在这里回落成某个“差不多”的值 —— 回落的症状是界面上一句听起来正常、
但依据不存在的推荐理由。
"""

from __future__ import annotations

from enum import StrEnum


class DimensionType(StrEnum):
    KIND = "kind"
    GROUP = "group"
    SOURCE = "source"
    ACTOR = "actor_account"
    KEYWORD = "keyword_theme"
    RECENCY = "recency"
    CONTENT_FORM = "content_form"


class WeightBand(StrEnum):
    STRONG_NEGATIVE = "strong_negative"
    WEAK_NEGATIVE = "weak_negative"
    NEUTRAL = "neutral"
    WEAK_POSITIVE = "weak_positive"
    STRONG_POSITIVE = "strong_positive"


class ConfidenceBand(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class SignalType(StrEnum):
    EXPOSURE = "exposure"
    EXPAND = "expand"
    DWELL = "dwell"
    INTERESTED = "interested"
    NOT_INTERESTED = "not_interested"
    LATER = "later"
    READ = "read"
    DELETE = "delete"
    UNDELETE = "undelete"
    KIND_CHANGE = "kind_change"
    SEARCH = "search"
    FILTER = "filter"
    SKIP = "skip"


class Surface(StrEnum):
    DIGEST = "digest"
    STREAM = "stream"
    RECOMMEND = "recommend"
    SEARCH = "search"
    FILTER = "filter"


class EvidenceClass(StrEnum):
    NEUTRAL = "neutral"
    LEARNING = "learning"
    EXPLICIT = "explicit"


class MatchBand(StrEnum):
    STRONG = "strong"
    WEAK = "weak"
    NEUTRAL = "neutral"
    EXPLORATION = "exploration"


class ProfileStatus(StrEnum):
    COLD_START = "cold_start"
    ACCUMULATING = "accumulating"
    READY = "ready"


class ReasonCode(StrEnum):
    KIND_STRONG = "kind_strong"
    KIND_WEAK = "kind_weak"
    GROUP_STRONG = "group_strong"
    GROUP_WEAK = "group_weak"
    SOURCE_STRONG = "source_strong"
    SOURCE_WEAK = "source_weak"
    KEYWORD_THEME = "keyword_theme"
    CONTENT_FORM = "content_form"
    RECENCY_FRESH = "recency_fresh"
    MANUAL_BOOST = "manual_boost"
    EXPLORATION = "exploration"
    GENERIC_TIME = "generic_time"


class DegradeCode(StrEnum):
    COMPUTE_TIMEOUT = "compute_timeout"
    MODEL_TIMEOUT = "model_timeout"
    PROFILE_UNAVAILABLE = "profile_unavailable"
    MODEL_NOT_ENABLED = "model_not_enabled"


class SettingsSource(StrEnum):
    BUILTIN = "builtin"
    USER = "user"
    IMPORTED = "imported"


class EndpointClass(StrEnum):
    LOCAL = "local"
    CLOUD = "cloud"


class OverrideDirection(StrEnum):
    BOOST = "boost"
    REDUCE = "reduce"
    BLOCK = "block"


class EmptyReason(StrEnum):
    NO_CANDIDATES = "no_candidates"


class ActionType(StrEnum):
    CLEAR = "clear"
    DISABLE = "disable"
    ENABLE = "enable"
    PAUSE = "pause"
    RESUME = "resume"
    EXPORT = "export"
    MODEL_ALLOW = "model_allow"


class ReasonOption(StrEnum):
    IRRELEVANT = "irrelevant"
    SEEN = "seen"
    UNTRUSTED_SOURCE = "untrusted_source"
    TOO_OLD = "too_old"


DIMENSION_TYPES: tuple[str, ...] = tuple(x.value for x in DimensionType)
WEIGHT_BANDS: tuple[str, ...] = tuple(x.value for x in WeightBand)
CONFIDENCE_BANDS: tuple[str, ...] = tuple(x.value for x in ConfidenceBand)
SIGNAL_TYPES: tuple[str, ...] = tuple(x.value for x in SignalType)
SURFACES: tuple[str, ...] = tuple(x.value for x in Surface)
EVIDENCE_CLASSES: tuple[str, ...] = tuple(x.value for x in EvidenceClass)
MATCH_BANDS: tuple[str, ...] = tuple(x.value for x in MatchBand)
PROFILE_STATUSES: tuple[str, ...] = tuple(x.value for x in ProfileStatus)
REASON_OPTIONS: tuple[str, ...] = tuple(x.value for x in ReasonOption)

#: 权重档位 → 计分数值。强负向不参与求和：它命中即否决。
WEIGHT_VALUES: dict[str, float] = {
    WeightBand.STRONG_POSITIVE.value: 3.0,
    WeightBand.WEAK_POSITIVE.value: 1.0,
    WeightBand.NEUTRAL.value: 0.0,
    WeightBand.WEAK_NEGATIVE.value: -1.0,
    WeightBand.STRONG_NEGATIVE.value: -3.0,
}

#: 各维度类型在推荐打分中的相对权重。
DIMENSION_WEIGHTS: dict[str, float] = {
    DimensionType.KIND.value: 1.0,
    DimensionType.GROUP.value: 1.0,
    DimensionType.SOURCE.value: 1.0,
    DimensionType.ACTOR.value: 1.0,
    DimensionType.KEYWORD.value: 0.75,
    DimensionType.RECENCY.value: 1.0,
    DimensionType.CONTENT_FORM.value: 0.5,
}

#: 信号类型 → 原始权重（曝光、稍后看、已读刻意是 0）。
SIGNAL_WEIGHTS: dict[str, float] = {
    SignalType.EXPOSURE.value: 0.0,
    SignalType.EXPAND.value: 0.5,
    SignalType.DWELL.value: 0.5,
    SignalType.INTERESTED.value: 3.0,
    SignalType.NOT_INTERESTED.value: -3.0,
    SignalType.DELETE.value: -3.0,
    SignalType.UNDELETE.value: 0.0,
    SignalType.KIND_CHANGE.value: 0.0,
    SignalType.SEARCH.value: 0.5,
    SignalType.FILTER.value: 0.5,
    SignalType.LATER.value: 0.0,
    SignalType.READ.value: 0.0,
    SignalType.SKIP.value: -1.0,
}

#: 信号类型 → 证据类。曝光/稍后看/已读不是偏好证据。
SIGNAL_EVIDENCE: dict[str, str] = {
    SignalType.EXPOSURE.value: EvidenceClass.NEUTRAL.value,
    SignalType.EXPAND.value: EvidenceClass.LEARNING.value,
    SignalType.DWELL.value: EvidenceClass.LEARNING.value,
    SignalType.INTERESTED.value: EvidenceClass.EXPLICIT.value,
    SignalType.NOT_INTERESTED.value: EvidenceClass.EXPLICIT.value,
    SignalType.DELETE.value: EvidenceClass.EXPLICIT.value,
    SignalType.UNDELETE.value: EvidenceClass.NEUTRAL.value,
    SignalType.KIND_CHANGE.value: EvidenceClass.EXPLICIT.value,
    SignalType.SEARCH.value: EvidenceClass.LEARNING.value,
    SignalType.FILTER.value: EvidenceClass.LEARNING.value,
    SignalType.LATER.value: EvidenceClass.NEUTRAL.value,
    SignalType.READ.value: EvidenceClass.NEUTRAL.value,
    SignalType.SKIP.value: EvidenceClass.LEARNING.value,
}

#: 内容形态维度 → 中文展示名。
CONTENT_FORM_LABELS: dict[str, str] = {
    "has_detail": "带详情",
    "has_link": "带链接",
    "has_amount": "有金额",
    "has_place": "有地点",
    "has_start": "有开始时刻",
}

RECENCY_KEY = "fresh"
RECENCY_LABEL = "偏好新内容"


def weight_value(band: str) -> float:
    """取档位计分值；未知档位直接失败。"""
    try:
        return WEIGHT_VALUES[band]
    except KeyError:
        raise ValueError(f"不认识的权重档位：{band!r}") from None


def is_veto(band: str) -> bool:
    """强负向是否命中即否决。"""
    return band == WeightBand.STRONG_NEGATIVE.value
