"""信号 → 维度证据的纯函数。

强度表是需求 5.1 的直接落点：曝光只用于频控，稍后看与已读不计负向，
显式反馈与删除是强信号，改类目双向生效。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from yechao.domain.preference import keywords as kw
from yechao.domain.preference import vocab


@dataclass(frozen=True)
class Signal:
    signal_id: str
    client_event_id: str
    item_id: int
    signal_type: str
    occurred_at: int
    surface: str = vocab.Surface.RECOMMEND.value
    reason_code: str | None = None
    old_kind: str | None = None
    new_kind: str | None = None
    duration_ms: int = 0
    terms: tuple[str, ...] = ()
    revocable: bool = True
    revoked: bool = False
    revoked_at: int | None = None
    item_invalidated: bool = False


@dataclass(frozen=True)
class DimensionEvidence:
    dimension_type: str
    dimension_key: str
    weight: float
    evidence_class: str


def is_signal_type(value: object) -> bool:
    return str(value) in vocab.SIGNAL_TYPES


def _source_slugs(sources: object) -> list[str]:
    out: list[str] = []
    for item in sources or ():
        if isinstance(item, dict):
            s = str(item.get("source") or "").strip()
        else:
            s = str(getattr(item, "source", "") or "").strip()
        if s and s not in out:
            out.append(s)
    return out


def _is_fresh(item: Any, now: int, window_days: int) -> bool:
    age = now - int(getattr(item, "event_ts", now))
    return age >= 0 and age <= window_days * 86400 * 0.25


def derive_evidence(
    signal: Signal,
    *,
    item: Any,
    sources: object = (),
    now: int,
    window_days: int,
    known_names: object = (),
    known_kinds: object = (),
) -> list[DimensionEvidence]:
    """把一条信号折叠成 1–7 条维度证据。

    匿名条目（`actor_account is None`）不进入发送者维度；主题词必须过
    `is_valid_theme_key`，失败即丢弃。
    """
    t = signal.signal_type
    weight = vocab.SIGNAL_WEIGHTS.get(t)
    evidence_class = vocab.SIGNAL_EVIDENCE.get(t)
    if weight is None or evidence_class is None:
        raise ValueError(f"不认识的信号类型：{t!r}")
    if t in (
        vocab.SignalType.EXPOSURE.value,
        vocab.SignalType.LATER.value,
        vocab.SignalType.READ.value,
        vocab.SignalType.UNDELETE.value,
    ):
        return []
    if t == vocab.SignalType.DWELL.value and int(signal.duration_ms) < 5000:
        return []

    acc: dict[tuple[str, str], DimensionEvidence] = {}

    def add(dtype: str, key: str, w: float, cls: str = evidence_class) -> None:
        if not key or w == 0:
            return
        k = (dtype, key)
        prev = acc.get(k)
        if prev is None:
            acc[k] = DimensionEvidence(dtype, key, float(w), cls)
        else:
            acc[k] = DimensionEvidence(dtype, key, prev.weight + float(w), cls)

    if t == vocab.SignalType.KIND_CHANGE.value:
        add(
            vocab.DimensionType.KIND.value,
            str(signal.old_kind or "").strip(),
            -2.0,
            vocab.EvidenceClass.EXPLICIT.value,
        )
        add(
            vocab.DimensionType.KIND.value,
            str(signal.new_kind or "").strip(),
            +2.0,
            vocab.EvidenceClass.EXPLICIT.value,
        )
    elif t in (vocab.SignalType.SEARCH.value, vocab.SignalType.FILTER.value):
        for term in signal.terms or ():
            s = str(term).strip()
            if s in set(map(str, known_kinds or ())):
                add(vocab.DimensionType.KIND.value, s, 0.5)
            elif kw.is_valid_theme_key(s, known_names):
                add(vocab.DimensionType.KEYWORD.value, s, 0.5)
            else:
                # 脱敏失败就丢弃，不静默改写成别的词。
                continue
    else:
        kind = str(getattr(item, "kind", "") or "").strip()
        add(vocab.DimensionType.KIND.value, kind, weight)

        group_id = getattr(item, "group_id", None)
        if group_id is not None:
            add(vocab.DimensionType.GROUP.value, f"g:{group_id}", weight)

        slugs = _source_slugs(sources)
        if slugs:
            share = weight / len(slugs)
            for slug in slugs:
                add(vocab.DimensionType.SOURCE.value, slug, share)

        actor = getattr(item, "actor_account", None)
        if actor is not None:
            add(vocab.DimensionType.ACTOR.value, str(actor), weight)

        for key, field in (
            ("has_detail", "detail"),
            ("has_link", "links"),
            ("has_amount", "amount"),
            ("has_place", "place"),
            ("has_start", "start_ts"),
        ):
            value = getattr(item, field, None)
            if value:
                add(vocab.DimensionType.CONTENT_FORM.value, key, weight * 0.5)

        if t in (vocab.SignalType.EXPAND.value, vocab.SignalType.INTERESTED.value):
            if _is_fresh(item, now, window_days):
                add(
                    vocab.DimensionType.RECENCY.value,
                    vocab.RECENCY_KEY,
                    0.5 if t == vocab.SignalType.EXPAND.value else 1.0,
                )

    if signal.reason_code == vocab.ReasonOption.TOO_OLD.value:
        add(
            vocab.DimensionType.RECENCY.value,
            vocab.RECENCY_KEY,
            1.0,
            vocab.EvidenceClass.EXPLICIT.value,
        )

    return list(acc.values())


def negate(evidence: list[DimensionEvidence]) -> list[DimensionEvidence]:
    """撤销时用于抵消原证据。"""
    return [
        DimensionEvidence(
            e.dimension_type, e.dimension_key, -e.weight, e.evidence_class
        )
        for e in evidence
    ]


def merge_key(signal_type: str) -> str:
    """10 分钟归并的分组键：展开与停留属于同一组学习证据。"""
    if signal_type in (vocab.SignalType.EXPAND.value, vocab.SignalType.DWELL.value):
        return vocab.SignalType.EXPAND.value
    return signal_type
