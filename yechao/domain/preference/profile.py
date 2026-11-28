"""偏好画像的折叠、衰减与校验规则。"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import vocab

DECAY_HALF_LIFE_DAYS = 30
SECONDS_PER_DAY = 86400


@dataclass(frozen=True)
class DimensionStat:
    dimension_type: str
    dimension_key: str
    label: str
    band: str
    confidence: str
    learning_count: int
    explicit_count: int
    learning_mass: float
    explicit_mass: float
    score: float
    last_evidence_at: int
    manual_override: str | None = None


def decay_factor(days: float) -> float:
    if days <= 0:
        return 1.0
    return 0.5 ** (days / DECAY_HALF_LIFE_DAYS)


def decay_state(state: dict, now: int) -> dict:
    """惰性衰减：分数与“质量”随时间减半，原始计数不变。"""
    snapshot = dict(state)
    last = int(snapshot.get("last_decay_at") or now)
    days = (now - last) / SECONDS_PER_DAY
    factor = decay_factor(days)
    snapshot["score"] = float(snapshot.get("score") or 0.0) * factor
    snapshot["learning_mass"] = float(snapshot.get("learning_mass") or 0.0) * factor
    snapshot["explicit_mass"] = float(snapshot.get("explicit_mass") or 0.0) * factor
    snapshot["last_decay_at"] = now
    return snapshot


def add_evidence(state: dict, evidence: dict, now: int) -> dict:
    """先衰减，再叠加新证据；计数只增不减。"""
    snapshot = decay_state(state, now)
    weight = float(evidence.get("weight") or 0.0)
    snapshot["score"] = float(snapshot.get("score") or 0.0) + weight

    cls = str(evidence.get("evidence_class") or "")
    if cls == vocab.EvidenceClass.LEARNING.value:
        snapshot["learning_count"] = int(snapshot.get("learning_count") or 0) + 1
        snapshot["learning_mass"] = float(snapshot.get("learning_mass") or 0.0) + abs(
            weight
        )
        snapshot["last_evidence_at"] = now
    elif cls == vocab.EvidenceClass.EXPLICIT.value:
        snapshot["explicit_count"] = int(snapshot.get("explicit_count") or 0) + 1
        snapshot["explicit_mass"] = float(snapshot.get("explicit_mass") or 0.0) + abs(
            weight
        )
        snapshot["last_evidence_at"] = now
    return snapshot


def confidence_of(state: dict, now: int) -> str:
    """置信度判定，边界与需求 5.2 一致。"""
    learning_count = int(state.get("learning_count") or 0)
    explicit_count = int(state.get("explicit_count") or 0)
    learning_mass = float(state.get("learning_mass") or 0.0)
    explicit_mass = float(state.get("explicit_mass") or 0.0)
    last = int(state.get("last_evidence_at") or 0)

    if explicit_count > 0 and now - last <= 90 * SECONDS_PER_DAY:
        return vocab.ConfidenceBand.HIGH.value
    if learning_count >= 10 or learning_mass >= 10:
        return vocab.ConfidenceBand.HIGH.value
    if learning_count >= 3 or learning_mass >= 3:
        return vocab.ConfidenceBand.MEDIUM.value
    if learning_count > 0 or explicit_count > 0:
        return vocab.ConfidenceBand.LOW.value
    return vocab.ConfidenceBand.LOW.value


def band_of(score: float, learning_count: int, explicit_count: int) -> str:
    """净分档位 + 强档门槛。"""
    if score >= 6:
        band = vocab.WeightBand.STRONG_POSITIVE.value
    elif score >= 1.5:
        band = vocab.WeightBand.WEAK_POSITIVE.value
    elif score > -1.5:
        band = vocab.WeightBand.NEUTRAL.value
    elif score > -6:
        band = vocab.WeightBand.WEAK_NEGATIVE.value
    else:
        band = vocab.WeightBand.STRONG_NEGATIVE.value

    if band in (
        vocab.WeightBand.STRONG_POSITIVE.value,
        vocab.WeightBand.STRONG_NEGATIVE.value,
    ) and not (learning_count >= 10 or explicit_count >= 1):
        band = (
            vocab.WeightBand.WEAK_POSITIVE.value
            if score > 0
            else vocab.WeightBand.WEAK_NEGATIVE.value
        )
    return band


def status_of(confidences: list[str]) -> str:
    high = sum(1 for c in confidences if c == vocab.ConfidenceBand.HIGH.value)
    mid = sum(1 for c in confidences if c == vocab.ConfidenceBand.MEDIUM.value)
    if high >= 2 or (high >= 1 and mid >= 2):
        return vocab.ProfileStatus.READY.value
    if high + mid == 0:
        return vocab.ProfileStatus.COLD_START.value
    return vocab.ProfileStatus.ACCUMULATING.value


def to_stat(
    state: dict, *, label: str, override: dict | None = None, now: int
) -> DimensionStat:
    learning_count = int(state.get("learning_count") or 0)
    explicit_count = int(state.get("explicit_count") or 0)
    score = float(state.get("score") or 0.0)
    band = band_of(score, learning_count, explicit_count)
    override_code = None
    if override:
        direction = str(override.get("direction") or "")
        expires = override.get("expires_at")
        if not (expires is not None and int(expires) <= now):
            override_code = direction
            if direction == vocab.OverrideDirection.BOOST.value:
                band = vocab.WeightBand.STRONG_POSITIVE.value
            elif direction == vocab.OverrideDirection.REDUCE.value:
                band = vocab.WeightBand.STRONG_NEGATIVE.value
            elif direction == vocab.OverrideDirection.BLOCK.value:
                if band in (
                    vocab.WeightBand.STRONG_POSITIVE.value,
                    vocab.WeightBand.WEAK_POSITIVE.value,
                ):
                    band = vocab.WeightBand.NEUTRAL.value
    return DimensionStat(
        dimension_type=str(state.get("dimension_type") or ""),
        dimension_key=str(state.get("dimension_key") or ""),
        label=label,
        band=band,
        confidence=confidence_of(state, now),
        learning_count=learning_count,
        explicit_count=explicit_count,
        learning_mass=float(state.get("learning_mass") or 0.0),
        explicit_mass=float(state.get("explicit_mass") or 0.0),
        score=score,
        last_evidence_at=int(state.get("last_evidence_at") or 0),
        manual_override=override_code,
    )


def validate_profile(dimensions: list[dict]) -> list[str]:
    """返回问题列表；为空表示画像完整合法。"""
    problems: list[str] = []
    summary: set[str] = set()
    for row in dimensions:
        dtype = str(row.get("dimension_type") or "")
        if dtype not in vocab.DIMENSION_TYPES:
            problems.append(f"未知维度类型：{dtype!r}")
            continue
        if str(row.get("dimension_key") or "") == "":
            summary.add(dtype)
        for count_key in ("learning_count", "explicit_count"):
            value = row.get(count_key)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                problems.append(f"{dtype}.{count_key} 必须是非负整数，现在是 {value!r}")
        if str(row.get("band") or "") not in vocab.WEIGHT_BANDS:
            problems.append(f"{dtype} 的档位不认识：{row.get('band')!r}")
        if str(row.get("confidence") or "") not in vocab.CONFIDENCE_BANDS:
            problems.append(f"{dtype} 的置信度不认识：{row.get('confidence')!r}")
        score = row.get("score")
        if (
            not isinstance(score, (int, float))
            or isinstance(score, bool)
            or not math.isfinite(float(score))
        ):
            problems.append(f"{dtype} 的分数不合法：{score!r}")
    missing = set(vocab.DIMENSION_TYPES) - summary
    if missing:
        problems.append(f"缺失维度汇总行：{sorted(missing)}")
    return problems
