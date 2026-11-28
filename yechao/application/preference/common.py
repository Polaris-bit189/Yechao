"""偏好用例共用的小工具：展示名解析、画像快照拼装。"""

from __future__ import annotations

from typing import Any

from yechao.domain.preference import profile as dprof
from yechao.domain.preference import vocab


def category_labels(config: Any) -> dict[str, str]:
    try:
        return {c.slug: c.label for c in config.categories().categories}
    except Exception:
        return {}


def group_labels(config: Any) -> dict[int, str]:
    try:
        return {int(g.id): str(g.name or f"群{g.id}") for g in config.groups()}
    except Exception:
        return {}


def person_labels(config: Any) -> dict[int, str]:
    try:
        return {
            int(p.account): str(p.label or f"成员{p.account}") for p in config.persons()
        }
    except Exception:
        return {}


def dimension_label(dimension_type: str, dimension_key: str, config: Any) -> str:
    if dimension_type == vocab.DimensionType.KIND.value:
        return category_labels(config).get(dimension_key, dimension_key)
    if dimension_type == vocab.DimensionType.GROUP.value:
        raw = dimension_key[2:] if dimension_key.startswith("g:") else dimension_key
        try:
            return group_labels(config).get(int(raw), f"群{raw}")
        except ValueError:
            return dimension_key
    if dimension_type == vocab.DimensionType.ACTOR.value:
        try:
            return person_labels(config).get(int(dimension_key), "某成员")
        except ValueError:
            return "某成员"
    if dimension_type == vocab.DimensionType.SOURCE.value:
        return dimension_key
    if dimension_type == vocab.DimensionType.KEYWORD.value:
        return dimension_key
    if dimension_type == vocab.DimensionType.RECENCY.value:
        return vocab.RECENCY_LABEL
    if dimension_type == vocab.DimensionType.CONTENT_FORM.value:
        return vocab.CONTENT_FORM_LABELS.get(dimension_key, dimension_key)
    return dimension_key


def active_override_map(overrides: list[Any], now: int) -> dict:
    out = {}
    for override in overrides or ():
        expires = override.get("expires_at")
        if expires is not None and int(expires) <= now:
            continue
        if int(override.get("revoked") or 0):
            continue
        out[
            (str(override.get("dimension_type")), str(override.get("dimension_key")))
        ] = override
    return out


def stats_from_states(
    states: list[Any], *, now: int, config: Any, overrides: list[Any] = ()
) -> dict:
    override_map = active_override_map(overrides, now)
    out: dict = {}
    for state in states or ():
        data = dict(state)
        key = (str(data.get("dimension_type")), str(data.get("dimension_key")))
        if not key[1]:
            continue
        label = dimension_label(key[0], key[1], config)
        stat = dprof.to_stat(data, label=label, override=override_map.get(key), now=now)
        out[key] = _stat_dict(stat)
    return out


def _stat_dict(stat: "dprof.DimensionStat") -> dict:
    return {
        "dimension_type": stat.dimension_type,
        "dimension_key": stat.dimension_key,
        "label": stat.label,
        "band": stat.band,
        "confidence": stat.confidence,
        "learning_count": stat.learning_count,
        "explicit_count": stat.explicit_count,
        "learning_mass": stat.learning_mass,
        "explicit_mass": stat.explicit_mass,
        "score": stat.score,
        "last_evidence_at": stat.last_evidence_at,
        "manual_override": stat.manual_override,
    }


_CONF_ORDER = {
    vocab.ConfidenceBand.LOW.value: 0,
    vocab.ConfidenceBand.MEDIUM.value: 1,
    vocab.ConfidenceBand.HIGH.value: 2,
}
_BAND_ORDER = {
    vocab.WeightBand.NEUTRAL.value: 0,
    vocab.WeightBand.WEAK_POSITIVE.value: 1,
    vocab.WeightBand.WEAK_NEGATIVE.value: -1,
    vocab.WeightBand.STRONG_POSITIVE.value: 2,
    vocab.WeightBand.STRONG_NEGATIVE.value: -2,
}


def profile_dimension_rows(stats: dict, *, version: int) -> list[dict]:
    """具体维度行 + 七类汇总行（汇总行的 key 为空串）。"""
    rows: list[dict] = []
    for (_, _key), stat in stats.items():
        rows.append(dict(stat, profile_version=version))

    by_type: dict[str, list[dict]] = {}
    for stat in stats.values():
        by_type.setdefault(str(stat["dimension_type"]), []).append(stat)

    for dtype in vocab.DIMENSION_TYPES:
        items = by_type.get(dtype, [])
        learning_count = sum(int(x["learning_count"]) for x in items)
        explicit_count = sum(int(x["explicit_count"]) for x in items)
        learning_mass = sum(float(x["learning_mass"]) for x in items)
        explicit_mass = sum(float(x["explicit_mass"]) for x in items)
        score = sum(float(x["score"]) for x in items)
        confidence = max(
            (str(x["confidence"]) for x in items),
            key=lambda c: _CONF_ORDER.get(c, 0),
            default=vocab.ConfidenceBand.LOW.value,
        )
        band = (
            max(
                (str(x["band"]) for x in items),
                key=lambda b: _BAND_ORDER.get(b, 0),
                default=vocab.WeightBand.NEUTRAL.value,
            )
            if items
            else vocab.WeightBand.NEUTRAL.value
        )
        last = max((int(x["last_evidence_at"]) for x in items), default=0)
        rows.append(
            {
                "profile_version": version,
                "dimension_type": dtype,
                "dimension_key": "",
                "label": "",
                "band": band,
                "confidence": confidence,
                "learning_count": learning_count,
                "explicit_count": explicit_count,
                "learning_mass": learning_mass,
                "explicit_mass": explicit_mass,
                "score": score,
                "last_evidence_at": last,
                "manual_override": None,
            }
        )
    return rows


def profile_status(stats: dict) -> str:
    confidences = [str(x["confidence"]) for x in stats.values()]
    return dprof.status_of(confidences)


def fold_evidence_into_states(
    states: list[Any], evidence: list[Any], *, now: int
) -> list[dict]:
    """惰性衰减已有状态，再叠加本次证据。返回完整状态列表。"""
    merged = {}
    for state in states or ():
        data = dict(state)
        merged[(str(data.get("dimension_type")), str(data.get("dimension_key")))] = data
    for item in evidence or ():
        data = (
            item
            if isinstance(item, dict)
            else {
                "dimension_type": item.dimension_type,
                "dimension_key": item.dimension_key,
                "weight": item.weight,
                "evidence_class": item.evidence_class,
            }
        )
        key = (str(data["dimension_type"]), str(data["dimension_key"]))
        base = merged.get(key) or {
            "dimension_type": key[0],
            "dimension_key": key[1],
            "score": 0.0,
            "last_decay_at": now,
            "learning_count": 0,
            "explicit_count": 0,
            "learning_mass": 0.0,
            "explicit_mass": 0.0,
            "last_evidence_at": 0,
        }
        merged[key] = dprof.add_evidence(base, data, now)
    return list(merged.values())
