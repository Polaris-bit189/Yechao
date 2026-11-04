"""推荐理由 —— 只使用真实存在的画像维度与展示名。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import rank as rank_mod
from . import vocab

_PHONE_OR_EMAIL = re.compile(r"(?:\d[\d\s\-()]{6,}\d)|(?:[^@\s]+@[^@\s]+\.[^@\s]+)")

GENERIC_TEXT = "按时间与紧迫程度推荐"


@dataclass(frozen=True)
class Reason:
    code: str
    text: str
    dimensions: list = field(default_factory=list)
    fallback: bool = False


def _looks_safe(text: str) -> bool:
    return _PHONE_OR_EMAIL.search(str(text or "")) is None


def _reason_for(contribution, cand):
    dtype = str(contribution["dimension_type"])
    label = str(contribution.get("label") or contribution.get("dimension_key") or "")
    negative = str(contribution.get("band")) in (
        vocab.WeightBand.WEAK_NEGATIVE.value,
        vocab.WeightBand.STRONG_NEGATIVE.value,
    )
    if negative:
        return None

    if dtype == vocab.DimensionType.KIND.value:
        strong = contribution["band"] == vocab.WeightBand.STRONG_POSITIVE.value
        return (
            vocab.ReasonCode.KIND_STRONG.value
            if strong
            else vocab.ReasonCode.KIND_WEAK.value,
            f"你常看「{label}」",
        )
    if dtype == vocab.DimensionType.GROUP.value:
        strong = contribution["band"] == vocab.WeightBand.STRONG_POSITIVE.value
        return (
            vocab.ReasonCode.GROUP_STRONG.value
            if strong
            else vocab.ReasonCode.GROUP_WEAK.value,
            f"「{label}」里的消息你常看",
        )
    if dtype == vocab.DimensionType.SOURCE.value:
        strong = contribution["band"] == vocab.WeightBand.STRONG_POSITIVE.value
        return (
            vocab.ReasonCode.SOURCE_STRONG.value
            if strong
            else vocab.ReasonCode.SOURCE_WEAK.value,
            f"你常看「{label}」来源的内容",
        )
    if dtype == vocab.DimensionType.KEYWORD.value:
        return vocab.ReasonCode.KEYWORD_THEME.value, f"你最近关注「{label}」"
    if dtype == vocab.DimensionType.CONTENT_FORM.value:
        return vocab.ReasonCode.CONTENT_FORM.value, f"你偏好{label}的内容"
    if dtype == vocab.DimensionType.RECENCY.value:
        return vocab.ReasonCode.RECENCY_FRESH.value, "你更关注新消息"
    return None


def generic_reason() -> Reason:
    return Reason(vocab.ReasonCode.GENERIC_TIME.value, GENERIC_TEXT, [], True)


def build_reasons(cand, stats, *, sources=(), now=0, window_days=365, limit=3):
    """按贡献从大到小取 1–3 条规则理由；证据缺失一律回退通用理由。"""
    detail = rank_mod.score_candidate(
        cand, stats, now=now, window_days=window_days, sources=sources
    )
    candidates = [
        c
        for c in detail.contributions
        if str(c.get("contribution", 0)) and float(c["contribution"]) > 0
    ]
    candidates.sort(key=lambda c: float(c["contribution"]), reverse=True)

    out: list[Reason] = []
    for contribution in candidates:
        result = _reason_for(contribution, cand)
        if result is None:
            continue
        code, text = result
        if not _looks_safe(text):
            return [generic_reason()]
        out.append(
            Reason(
                code=code,
                text=text,
                dimensions=[
                    {
                        "type": str(contribution["dimension_type"]),
                        "label": str(contribution.get("label") or ""),
                        "band": str(contribution.get("band") or ""),
                        "evidence_count": int(contribution.get("evidence_count") or 0),
                        "last_evidence_at": int(
                            contribution.get("last_evidence_at") or 0
                        ),
                    }
                ],
            )
        )
        if len(out) >= limit:
            break

    return out or [generic_reason()]
