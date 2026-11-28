"""画像增量折叠与全量重建用例。"""

from __future__ import annotations

from typing import Any

from yechao.application.jobs import new_run_id
from yechao.domain.errors import RebuildBusy
from yechao.domain.preference import profile as dprof

from .common import (
    fold_evidence_into_states,
    profile_dimension_rows,
    profile_status,
    stats_from_states,
)
from .deps import PREFERENCE_LOCK_NAME


def rebuild(deps: Any) -> dict:
    """对全部有效信号做一次聚合重建；失败保留上一活跃版本。"""
    now = deps.clock.now()
    owner = new_run_id()
    if not deps.lock.acquire(PREFERENCE_LOCK_NAME, owner, now=now, ttl=90):
        raise RebuildBusy()

    try:
        totals = deps.reader.signal_dimension_totals()
        merged: dict = {}
        for row in totals:
            key = (str(row["dimension_type"]), str(row["dimension_key"]))
            when = int(row["occurred_at"])
            base = merged.get(key) or {
                "dimension_type": key[0],
                "dimension_key": key[1],
                "score": 0.0,
                "last_decay_at": when,
                "learning_count": 0,
                "explicit_count": 0,
                "learning_mass": 0.0,
                "explicit_mass": 0.0,
                "last_evidence_at": 0,
            }
            merged[key] = dprof.add_evidence(base, row, when)

        states = [dprof.decay_state(state, now) for state in merged.values()]
        stats = stats_from_states(
            states, now=now, config=deps.config, overrides=deps.reader.overrides()
        )
        version = deps.reader.next_profile_version()
        status = profile_status(stats)
        profile = {
            "profile_version": version,
            "generated_at": now,
            "status": status,
            "signal_count": len(totals),
            "decay_half_life_days": 30,
            "used_model": False,
            "model_endpoint_class": None,
            "model_failure_code": None,
            "dimensions": profile_dimension_rows(stats, version=version),
        }
        deps.signals.replace_profile(profile)
        return {
            "profile_version": version,
            "status": status,
            "signal_count": len(totals),
        }
    finally:
        deps.lock.release(PREFERENCE_LOCK_NAME, owner)


def incremental(deps: Any, *, evidence_count: int = 0) -> dict:
    """一次信号写入后画像已同步更新；这里只回答最新状态。"""
    profile = deps.reader.active_profile()
    if profile is None:
        raise RebuildBusy("画像还不可用，先积累反馈或执行全量重建")
    return {
        "profile_version": int(profile["profile_version"]),
        "status": str(profile["status"]),
        "signal_count": int(profile["signal_count"] or 0),
        "evidence_count": int(evidence_count),
    }
