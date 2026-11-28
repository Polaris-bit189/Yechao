"""推荐打分与排序 —— 全部为纯函数，结果可复现。"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from . import vocab

_TODO_LIKE = {"todo", "attend"}
_BAND_ORDER: dict[str, int] = {
    vocab.MatchBand.STRONG.value: 0,
    vocab.MatchBand.WEAK.value: 1,
    vocab.MatchBand.NEUTRAL.value: 2,
}


@dataclass(frozen=True)
class Candidate:
    item_id: int
    kind: str
    kind_label: str
    title: str
    detail: str | None
    event_ts: int
    deadline_ts: int | None
    group_id: int
    group_name: str
    actor: str | None
    actor_account: int | None
    place: str | None
    amount: str | None
    links: tuple[str, ...] = ()
    source_count: int = 0
    start_ts: int | None = None
    deleted: bool = False


@dataclass(frozen=True)
class ScoreDetail:
    candidate: Candidate
    score: float
    match_band: str
    contributions: list = field(default_factory=list)
    veto: bool = False
    overdue: bool = False


def candidate_from_item(item) -> Candidate:
    return Candidate(
        item_id=int(item.item_id),
        kind=str(item.kind),
        kind_label=str(getattr(item, "kind_label", "") or ""),
        title=str(item.title),
        detail=getattr(item, "detail", None),
        event_ts=int(item.event_ts),
        deadline_ts=getattr(item, "deadline_ts", None),
        group_id=int(item.group_id),
        group_name=str(getattr(item, "group_name", "") or ""),
        actor=getattr(item, "actor", None),
        actor_account=getattr(item, "actor_account", None),
        place=getattr(item, "place", None),
        amount=getattr(item, "amount", None),
        links=tuple(getattr(item, "links", ()) or ()),
        source_count=int(getattr(item, "source_count", 0) or 0),
        start_ts=getattr(item, "start_ts", None),
        deleted=bool(getattr(item, "deleted", False)),
    )


def _attribute(dimension_type, cand, sources):
    """候选条目在某一维度类型上的实际取值；不适用时返回 `None`。"""
    if dimension_type == vocab.DimensionType.KIND.value:
        return cand.kind or None
    if dimension_type == vocab.DimensionType.GROUP.value:
        return f"g:{cand.group_id}"
    if dimension_type == vocab.DimensionType.SOURCE.value:
        return tuple(sources) or None
    if dimension_type == vocab.DimensionType.ACTOR.value:
        return None if cand.actor_account is None else str(cand.actor_account)
    if dimension_type == vocab.DimensionType.KEYWORD.value:
        return f"{cand.title}\n{cand.detail or ''}"
    if dimension_type == vocab.DimensionType.RECENCY.value:
        return cand.event_ts
    if dimension_type == vocab.DimensionType.CONTENT_FORM.value:
        return {
            "has_detail": cand.detail,
            "has_link": cand.links,
            "has_amount": cand.amount,
            "has_place": cand.place,
            "has_start": cand.start_ts,
        }
    return None


def _matches(row, cand, sources, *, now, window_days):
    dtype = str(row.get("dimension_type") or "")
    key = str(row.get("dimension_key") or "")
    actual = _attribute(dtype, cand, sources)

    if dtype == vocab.DimensionType.SOURCE.value:
        return key if actual and key in set(actual) else False
    if dtype == vocab.DimensionType.ACTOR.value:
        return bool(actual) and key == actual
    if dtype == vocab.DimensionType.KEYWORD.value:
        return key in str(actual or "")
    if dtype == vocab.DimensionType.RECENCY.value:
        age = now - cand.event_ts
        return 0 <= age <= window_days * 86400 * 0.25
    if dtype == vocab.DimensionType.CONTENT_FORM.value:
        return bool((actual or {}).get(key))
    return key == actual


def filter_candidates(
    candidates, states, *, now, recently_recommended=(), skip_recent=False
):
    """按需求 5.3.3 的顺序过滤：软删 → 已读 → 屏蔽 → 稍后看 → 24h 已推荐。"""
    recent = set(recently_recommended or ())
    out = []
    for cand in candidates:
        if cand.deleted:
            continue
        state = states.get(cand.item_id) or {}
        if state.get("read_at"):
            continue
        blocked = state.get("blocked_until")
        if blocked is not None and int(blocked) > now:
            continue
        snoozed = state.get("snoozed_until")
        if snoozed is not None and int(snoozed) > now:
            continue
        if not skip_recent and cand.item_id in recent:
            continue
        out.append(cand)
    return out


def score_candidate(cand, stats, *, now, window_days, sources=()):
    contributions = []
    score = 0.0
    veto = False

    for row in stats.values():
        if not _matches(row, cand, sources, now=now, window_days=window_days):
            continue
        dtype = str(row.get("dimension_type") or "")
        key = str(row.get("dimension_key") or "")
        band = str(row.get("band") or vocab.WeightBand.NEUTRAL.value)
        dimension_weight = float(vocab.DIMENSION_WEIGHTS.get(dtype, 1.0))
        contribution = vocab.weight_value(band) * dimension_weight
        learning_count = int(row.get("learning_count") or 0)
        explicit_count = int(row.get("explicit_count") or 0)
        contributions.append(
            {
                "dimension_type": dtype,
                "dimension_key": key,
                "label": str(row.get("label") or ""),
                "band": band,
                "confidence": str(row.get("confidence") or ""),
                "evidence_count": learning_count + explicit_count,
                "last_evidence_at": int(row.get("last_evidence_at") or 0),
                "contribution": round(contribution, 6),
            }
        )
        score += contribution
        if vocab.is_veto(band):
            veto = True

    if veto:
        match_band = vocab.MatchBand.NEUTRAL.value
    elif score >= 4:
        match_band = vocab.MatchBand.STRONG.value
    elif score >= 1:
        match_band = vocab.MatchBand.WEAK.value
    else:
        match_band = vocab.MatchBand.NEUTRAL.value

    overdue = (
        cand.deadline_ts is not None
        and int(cand.deadline_ts) < now
        and cand.kind in _TODO_LIKE
    )
    return ScoreDetail(cand, round(score, 6), match_band, contributions, veto, overdue)


def deadline_bucket(cand, *, now):
    if cand.deadline_ts is None:
        return 1
    deadline = int(cand.deadline_ts)
    if deadline < now:
        return 3
    if deadline <= now + 72 * 3600:
        return 0
    return 2


def tie_hash(profile_version, item_id, now):
    raw = f"{profile_version}|{item_id}|{now // 3600}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _sort_key(detail, profile_version, now):
    return (
        _BAND_ORDER[detail.match_band],
        1 if detail.overdue else 0,
        deadline_bucket(detail.candidate, now=now),
        -detail.candidate.event_ts,
        tie_hash(profile_version, detail.candidate.item_id, now),
    )


def _group_key(detail):
    return detail.candidate.group_id, detail.candidate.kind


def _diversify_band(band_items, profile_version, now):
    """同档内贪心重排：同群或同类目连续不超过 3 条。"""
    relaxed = False
    out = list(band_items)
    i = 0
    while i < len(out):
        if i < 3:
            i += 1
            continue
        window = [_group_key(x) for x in out[i - 3 : i]]
        groups = {g for g, _ in window}
        kinds = {k for _, k in window}
        group_id, kind = _group_key(out[i])
        if group_id in groups or kind in kinds:
            swap = None
            for j in range(i + 1, len(out)):
                cand_group, cand_kind = _group_key(out[j])
                if cand_group not in groups and cand_kind not in kinds:
                    swap = j
                    break
            if swap is None:
                relaxed = True
            else:
                out[i], out[swap] = out[swap], out[i]
        i += 1
    return out, relaxed


def insert_exploration(result, picks, limit):
    """按固定间隔插入探索位，保持非探索条目相对顺序不变。"""
    if not picks:
        return result[:limit]
    interval = max(2, limit // max(1, len(picks)))
    merged = list(result)
    for offset, cand in enumerate(picks):
        pos = interval // 2 + offset * interval
        pos = min(pos, len(merged))
        merged.insert(pos, cand)
    return merged[:limit]
