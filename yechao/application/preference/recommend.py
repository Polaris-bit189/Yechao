"""推荐生成与日报推荐位用例。"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from typing import Any

from yechao.application.jobs import new_run_id
from yechao.domain.errors import RateLimited
from yechao.domain.preference import rank as rank_mod
from yechao.domain.preference import reasons as reason_mod
from yechao.domain.preference import vocab

from . import settings as set_uc
from .common import stats_from_states

CANDIDATE_LIMIT = 5000
MANUAL_REFRESH_SECONDS = 60
COMPUTE_TIMEOUT_MS = 1000


@dataclass
class RecommendationRun:
    run_id: str
    generated_at: int
    profile_version: int | None
    candidate_total: int = 0
    candidate_considered: int = 0
    returned: int = 0
    degraded: bool = False
    degrade_code: str | None = None
    empty_reason: str | None = None
    duration_ms: int = 0
    manual_refresh: bool = False
    no_change: bool = False
    filter_counts: dict = field(default_factory=dict)
    candidate_fingerprint: str = ""


def _gate(deps: Any):
    settings, _ = set_uc.current(deps)
    try:
        version = str(deps.protocol.detail().get("version") or "")
    except Exception:
        version = ""
    if not version or settings.accepted_privacy_version != version:
        return settings, "consent_required", "需先同意隐私协议"
    if not settings.enabled:
        return settings, "disabled", "个性化已关闭，当前按发布时间排序"
    if settings.paused_until and int(settings.paused_until) > deps.clock.now():
        return settings, "paused", "个性化暂停中，当前按时间与紧迫程度排序"
    return settings, None, None


def _fingerprint(candidates) -> str:
    raw = "|".join(
        f"{c.item_id}:{c.event_ts}:{c.deadline_ts or ''}"
        for c in sorted(candidates, key=lambda x: x.item_id)
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _simple_item(cand, index: int) -> dict:
    return {
        "item_id": cand.item_id,
        "rank": index,
        "match_band": vocab.MatchBand.NEUTRAL.value,
        "exploration": False,
        "exploration_dimension": None,
        "overdue": False,
        "profile_version": 0,
        "title": cand.title,
        "kind": cand.kind,
        "kind_label": cand.kind_label,
        "deadline_ts": cand.deadline_ts,
        "reasons": [],
    }


def _arrange(scored, *, limit, profile_version, now):
    ordered = sorted(
        scored,
        key=lambda d: (
            rank_mod._BAND_ORDER[d.match_band],
            1 if d.overdue else 0,
            rank_mod.deadline_bucket(d.candidate, now=now),
            -d.candidate.event_ts,
            rank_mod.tie_hash(profile_version, d.candidate.item_id, now),
        ),
    )
    by_band: dict[str, list] = {}
    for detail in ordered:
        by_band.setdefault(detail.match_band, []).append(detail)
    out = []
    relaxed = False
    for band in (
        vocab.MatchBand.STRONG.value,
        vocab.MatchBand.WEAK.value,
        vocab.MatchBand.NEUTRAL.value,
    ):
        chunk, band_relaxed = rank_mod._diversify_band(
            by_band.get(band, []), profile_version, now
        )
        out.extend(chunk)
        relaxed = relaxed or band_relaxed
    return out[:limit], relaxed


def _applicable_type(cand, existing_types):
    for dtype in vocab.DIMENSION_TYPES:
        if dtype in existing_types:
            continue
        if dtype == vocab.DimensionType.KIND.value and cand.kind:
            return dtype
        if dtype == vocab.DimensionType.GROUP.value:
            return dtype
        if dtype == vocab.DimensionType.ACTOR.value and cand.actor_account is not None:
            return dtype
        if dtype == vocab.DimensionType.KEYWORD.value and cand.title:
            return dtype
        if dtype == vocab.DimensionType.RECENCY.value and cand.event_ts:
            return dtype
        if dtype == vocab.DimensionType.CONTENT_FORM.value:
            return dtype
    return None


def _exploration_dimension(detail, stats, existing_types):
    for contribution in detail.contributions:
        stat = stats.get(
            (
                str(contribution["dimension_type"]),
                str(contribution["dimension_key"]),
            )
        )
        if stat and str(stat["confidence"]) == vocab.ConfidenceBand.LOW.value:
            return str(contribution["dimension_type"])
    return _applicable_type(detail.candidate, existing_types)


def _reason_out(reason) -> dict:
    return {"code": reason.code, "text": reason.text, "dimensions": reason.dimensions}


def recommend(
    deps: Any,
    *,
    limit: int,
    window_days: int,
    refresh: bool = False,
    for_digest: bool = False,
    record: bool = True,
) -> dict:
    clock_start = deps.clock.now()
    started = time.perf_counter()
    settings, off_reason, off_text = _gate(deps)

    since = clock_start - int(window_days) * 86400
    until = clock_start + 1
    candidate_total = int(deps.catalog.candidate_count(since=since, until=until))
    candidates = [
        rank_mod.candidate_from_item(x)
        for x in deps.catalog.candidates(
            since=since, until=until, limit=min(candidate_total, CANDIDATE_LIMIT)
        )
    ]
    truncated = candidate_total > len(candidates)
    fingerprint = _fingerprint(candidates)

    if refresh:
        last = deps.reader.last_manual_refresh_at()
        if last is not None and clock_start - int(last) < MANUAL_REFRESH_SECONDS:
            remaining = MANUAL_REFRESH_SECONDS - (clock_start - int(last))
            raise RateLimited(f"请 {remaining} 秒后再刷新", retry_after=remaining)

    if off_reason is not None:
        ranked = sorted(candidates, key=lambda c: (-c.event_ts, -c.item_id))[:limit]
        items = [_simple_item(c, i + 1) for i, c in enumerate(ranked)]
        return {
            "generated_at": clock_start,
            "profile_version": 0,
            "status": vocab.ProfileStatus.COLD_START.value,
            "personalized": False,
            "cold_start": False,
            "degraded": False,
            "degrade_code": None,
            "model_used": False,
            "no_change": False,
            "empty_reason": vocab.EmptyReason.NO_CANDIDATES.value
            if not items
            else None,
            "diversity_relaxed": False,
            "truncated": truncated,
            "candidate_total": candidate_total,
            "candidate_considered": len(candidates),
            "requested": limit,
            "returned": len(items),
            "cached_at": None,
            "reason_text": off_text,
            "items": items,
        }

    stats = stats_from_states(
        deps.reader.dimension_state(),
        now=clock_start,
        config=deps.config,
        overrides=deps.reader.overrides(),
    )
    states = deps.reader.item_states([c.item_id for c in candidates])
    recent = deps.reader.recently_recommended_item_ids(since=clock_start - 86400)
    eligible = rank_mod.filter_candidates(
        candidates,
        states,
        now=clock_start,
        recently_recommended=recent,
        skip_recent=refresh,
    )
    try:
        source_map = deps.catalog.sources_by_item([c.item_id for c in eligible])
    except Exception:
        source_map = {}

    scored = []
    for cand in eligible:
        detail = rank_mod.score_candidate(
            cand,
            stats,
            now=clock_start,
            window_days=int(window_days),
            sources=source_map.get(cand.item_id, ()),
        )
        if not detail.veto:
            scored.append(detail)

    profile = deps.reader.active_profile()
    profile_version = 0 if profile is None else int(profile["profile_version"])
    status = (
        vocab.ProfileStatus.COLD_START.value
        if profile is None
        else str(profile["status"])
    )
    cold_start = status == vocab.ProfileStatus.COLD_START.value

    base, diversity_relaxed = _arrange(
        scored, limit=limit, profile_version=profile_version, now=clock_start
    )

    picked = []
    if not for_digest and not cold_start and float(settings.exploration_ratio) > 0:
        chosen_ids = {d.candidate.item_id for d in base}
        existing_types = {str(key[0]) for key in stats}
        pool = []
        for detail in scored:
            if detail.candidate.item_id in chosen_ids:
                continue
            dim = _exploration_dimension(detail, stats, existing_types)
            if dim:
                pool.append((dim, detail.candidate))
        pool.sort(
            key=lambda pair: hashlib.sha256(
                f"{profile_version}|{pair[1].item_id}|{pair[0]}".encode("utf-8")
            ).hexdigest()[:16]
        )
        quota = max(1, int(limit * float(settings.exploration_ratio)))
        picked = pool[: min(quota, len(pool))]

    entries = [(detail, False, None) for detail in base]
    if picked:
        interval = max(2, limit // max(1, len(picked)))
        for offset, (dim, cand) in enumerate(picked):
            pos = min(interval // 2 + offset * interval, len(entries))
            entries.insert(pos, (cand, True, dim))
    entries = entries[:limit]

    items = []
    for index, (value, exploration, dim) in enumerate(entries, start=1):
        if exploration:
            cand = value
            detail = rank_mod.score_candidate(
                cand,
                stats,
                now=clock_start,
                window_days=int(window_days),
                sources=source_map.get(cand.item_id, ()),
            )
            match_band = vocab.MatchBand.EXPLORATION.value
            reason_rows = [
                reason_mod.Reason(
                    vocab.ReasonCode.EXPLORATION.value,
                    "探索你尚未覆盖或证据较少的维度",
                )
            ]
        else:
            detail = value
            cand = detail.candidate
            match_band = detail.match_band
            reason_rows = (
                []
                if cold_start
                else reason_mod.build_reasons(
                    cand,
                    stats,
                    sources=source_map.get(cand.item_id, ()),
                    now=clock_start,
                    window_days=int(window_days),
                )
            )
        items.append(
            {
                "item_id": cand.item_id,
                "rank": index,
                "match_band": match_band,
                "exploration": exploration,
                "exploration_dimension": dim,
                "overdue": detail.overdue,
                "profile_version": profile_version,
                "title": cand.title,
                "kind": cand.kind,
                "kind_label": cand.kind_label,
                "deadline_ts": cand.deadline_ts,
                "reasons": [_reason_out(r) for r in reason_rows],
            }
        )

    duration_ms = int((time.perf_counter() - started) * 1000)
    degraded = duration_ms > COMPUTE_TIMEOUT_MS
    if degraded:
        fallback = sorted(
            candidates,
            key=lambda c: (rank_mod.deadline_bucket(c, now=clock_start), -c.event_ts),
        )[:limit]
        items = [_simple_item(c, i + 1) for i, c in enumerate(fallback)]

    last = deps.reader.last_recommendation_run()
    no_change = bool(
        refresh
        and last is not None
        and int(last.get("profile_version") or 0) == profile_version
        and str(last.get("candidate_fingerprint") or "") == fingerprint
    )

    run = RecommendationRun(
        run_id=new_run_id(),
        generated_at=clock_start,
        profile_version=profile_version,
        candidate_total=candidate_total,
        candidate_considered=len(candidates),
        returned=len(items),
        degraded=degraded,
        degrade_code=vocab.DegradeCode.COMPUTE_TIMEOUT.value if degraded else None,
        empty_reason=vocab.EmptyReason.NO_CANDIDATES.value if not items else None,
        duration_ms=duration_ms,
        manual_refresh=bool(refresh),
        no_change=no_change,
        filter_counts={
            "seen": len(candidates),
            "eligible": len(eligible),
            "vetoed": len(eligible) - len(scored),
            "returned": len(items),
        },
        candidate_fingerprint=fingerprint,
    )
    deps.signals.record_recommendation(run, items, []) if record else None

    return {
        "generated_at": clock_start,
        "profile_version": profile_version,
        "status": status,
        "personalized": not degraded,
        "cold_start": cold_start,
        "degraded": degraded,
        "degrade_code": run.degrade_code,
        "model_used": False,
        "no_change": no_change,
        "empty_reason": run.empty_reason,
        "diversity_relaxed": diversity_relaxed,
        "truncated": truncated,
        "candidate_total": candidate_total,
        "candidate_considered": len(candidates),
        "requested": limit,
        "returned": len(items),
        "cached_at": None,
        "reason_text": (
            "个性化尚未生效，当前按时间与紧迫程度排序" if cold_start else None
        ),
        "items": items,
    }


def digest_slot(deps: Any, *, max_items: int = 3) -> dict:
    """日报“今日先看”：只从推荐前 10 取待办/到场或 72 小时内截止。"""
    settings, _ = set_uc.current(deps)
    result = recommend(
        deps,
        limit=10,
        window_days=int(settings.candidate_window_days),
        for_digest=True,
        record=False,
    )
    now = deps.clock.now()
    picks = []
    for item in result["items"][:10]:
        deadline = item.get("deadline_ts")
        eligible = item["kind"] in {"todo", "attend"} or (
            deadline is not None and int(deadline) <= now + 72 * 3600
        )
        if not eligible:
            continue
        reason = (item["reasons"] or [{}])[0]
        picks.append(
            {
                "rank": len(picks) + 1,
                "item_id": item["item_id"],
                "reason_code": reason.get("code", "generic_time"),
                "reason_text": reason.get("text", "按时间与紧迫程度推荐"),
                "overdue": item["overdue"],
            }
        )
        if len(picks) >= max_items:
            break
    return {
        "items": picks,
        "empty_reason": None
        if picks
        else (result.get("empty_reason") or "no_eligible_recommendation"),
    }
