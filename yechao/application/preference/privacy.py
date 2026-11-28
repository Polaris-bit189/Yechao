"""隐私视图与本地指标聚合。"""

from __future__ import annotations

import math

from yechao.application.audit import summarize
from yechao.domain.preference import vocab

from . import settings as set_uc


def privacy_section(deps) -> dict:
    """`/api/privacy` 新增的可选 `preference` 对象。"""
    settings, _ = set_uc.current(deps)
    profile = deps.reader.active_profile()
    metrics = deps.reader.metrics_snapshot(since=0)
    entries = deps.audit.read_all()
    summary = summarize(entries)

    last_egress = None
    field_classes: list[str] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        ts = entry.get("ts")
        if isinstance(ts, (int, float)) and math.isfinite(float(ts)):
            last_egress = max(last_egress or 0, int(ts))
        classes = entry.get("field_classes")
        if isinstance(classes, list):
            for name in classes:
                if str(name) not in field_classes:
                    field_classes.append(str(name))

    has_records = bool(entries)
    return {
        "profile_version": 0 if profile is None else int(profile["profile_version"]),
        "signal_count": int(metrics.get("signals_total") or 0),
        "last_analysis_at": None if profile is None else int(profile["generated_at"]),
        "last_egress_at": last_egress,
        "egress_surfaces": summary.surfaces,
        "egress_field_classes": field_classes,
        "egress_chars": int(summary.chars),
        "names_were_checked": bool(summary.names_were_checked),
        "model_analysis": bool(settings.model_analysis),
        "storage_scope": "本机 SQLite 或本租户 MySQL",
        "has_records": has_records,
        "records_hint": None if has_records else "暂无出网记录",
    }


def _percentile(values: list[int], ratio: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(ratio * (len(ordered) - 1)))))
    return int(ordered[index])


def metrics(deps) -> dict:
    """`/api/preference/metrics` —— 分母为 0 时必须返回 `null` 与说明。"""
    now = deps.clock.now()
    since = now - 86400
    snapshot = deps.reader.metrics_snapshot(since=since)
    durations = deps.reader.recommendation_durations(since=since)

    total = int(snapshot.get("impressions") or 0)
    hits = int(snapshot.get("clicks") or 0)
    rate = None if total == 0 else hits / total
    display = (
        "无法计算（分母为 0）"
        if rate is None
        else (f"{hits}/{total} = {rate * 100:.1f}%")
    )

    return {
        "generated_at": now,
        "recommendation": {
            "requests": int(snapshot.get("runs") or 0),
            "avg_ms": int(round(float(snapshot.get("duration_avg") or 0))),
            "p95_ms": _percentile(durations, 0.95),
            "degraded_count": int(snapshot.get("degraded_count") or 0),
            "degraded_by_code": snapshot.get("degraded_by_code") or {},
            "empty_by_reason": snapshot.get("empty_by_reason") or {},
        },
        "signals": {
            "total": int(snapshot.get("signals_total") or 0),
            "recorded_24h": int(snapshot.get("signals_recent") or 0),
            "write_failures_in_process": int(_PROCESS_FAILURES.get("signal_write", 0)),
            "write_failures_note": "进程内计数，重启归零",
        },
        "profiles": {
            "updates_ok": int(snapshot.get("runs") or 0),
            "updates_failed": int(_PROCESS_FAILURES.get("profile_update", 0)),
            "last_generated_at": _last_profile_at(deps),
        },
        "model": {
            "calls_ok": 0,
            "calls_failed": int(_PROCESS_FAILURES.get("model_call", 0)),
            "last_call_at": None,
            "model_analysis": bool(set_uc.current(deps)[0].model_analysis),
        },
        "feedback": {
            name: int((snapshot.get("feedback") or {}).get(name, 0))
            for name in (
                vocab.SignalType.INTERESTED.value,
                vocab.SignalType.NOT_INTERESTED.value,
                vocab.SignalType.LATER.value,
                vocab.SignalType.READ.value,
            )
        },
        "click_rate": {
            "hit": hits,
            "total": total,
            "rate": rate,
            "display": display,
        },
    }


_PROCESS_FAILURES: dict[str, int] = {}


def note_failure(kind: str) -> None:
    _PROCESS_FAILURES[kind] = int(_PROCESS_FAILURES.get(kind, 0)) + 1


def _last_profile_at(deps) -> int | None:
    profile = deps.reader.active_profile()
    return None if profile is None else int(profile["generated_at"])
