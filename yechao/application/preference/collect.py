"""信号采集与撤销用例。"""

from __future__ import annotations

import uuid
from typing import Any

from yechao.domain.errors import (
    ConsentRequired,
    NotFound,
    PersonalizationOff,
    ValidationError,
)
from yechao.domain.preference import signals as sig_mod
from yechao.domain.preference import vocab

from . import settings as set_uc
from .common import (
    fold_evidence_into_states,
    profile_dimension_rows,
    profile_status,
    stats_from_states,
)

RECENT_WINDOW = 600


def _new_signal_id() -> str:
    return "s-" + uuid.uuid4().hex[:16]


def _require_consent(deps: Any):
    settings, _ = set_uc.current(deps)
    version = ""
    try:
        version = str(deps.protocol.detail().get("version") or "")
    except Exception:
        version = ""
    if not version or settings.accepted_privacy_version != version:
        raise ConsentRequired("需先同意当前版本的隐私协议")
    if not settings.enabled:
        raise PersonalizationOff("个性化已关闭，先开启后再反馈", reason_code="disabled")
    if settings.paused_until and int(settings.paused_until) > deps.clock.now():
        raise PersonalizationOff(
            "个性化暂停中，暂停期内不记录反馈", reason_code="paused"
        )
    return settings


def _int(payload: dict, name: str, *, default: Any = None) -> int:
    value = payload.get(name, default)
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValidationError(f"{name} 必须是整数", field=name) from None


def _receipt(signal: dict, *, deduped: bool, item_state: dict | None) -> dict:
    return {
        "recorded": True,
        "deduped": deduped,
        "signal_id": str(signal["signal_id"]),
        "revocable": bool(signal["revocable"]),
        "item_state": None
        if item_state is None
        else {
            "read": bool(item_state.get("read_at")),
            "snoozed_until": item_state.get("snoozed_until"),
            "blocked_until": item_state.get("blocked_until"),
        },
    }


def _merge_recent(deps: Any, item_id: int, signal_type: str, since: int):
    if signal_type in (vocab.SignalType.EXPAND.value, vocab.SignalType.DWELL.value):
        for name in (vocab.SignalType.EXPAND.value, vocab.SignalType.DWELL.value):
            found = deps.signals.recent_signal(item_id, name, since=since)
            if found is not None:
                return found
        return None
    return deps.signals.recent_signal(item_id, signal_type, since=since)


def _project_state(
    signals: list[Any], *, item_id: int, now: int, block_days: int
) -> dict:
    state = {
        "item_id": item_id,
        "read_at": None,
        "read_surface": None,
        "snoozed_until": None,
        "blocked_until": None,
        "block_reason": None,
        "updated_at": now,
    }
    for signal in sorted(signals, key=lambda x: int(x["occurred_at"])):
        if int(signal.get("revoked") or 0) or int(signal.get("item_invalidated") or 0):
            continue
        t = str(signal["signal_type"])
        when = int(signal["occurred_at"])
        if t == vocab.SignalType.READ.value:
            state["read_at"] = when
            state["read_surface"] = signal.get("source_surface")
        elif t == vocab.SignalType.LATER.value:
            state["snoozed_until"] = when + 86400
        elif t == vocab.SignalType.NOT_INTERESTED.value:
            state["blocked_until"] = when + block_days * 86400
            state["block_reason"] = signal.get("reason_code")
    return state


def record(deps: Any, payload: Any) -> dict:
    """记录一条行为信号；反馈类型走同一入口。"""
    if not isinstance(payload, dict):
        raise ValidationError("信号必须是一个对象")
    settings = _require_consent(deps)
    now = deps.clock.now()

    signal_type = str(payload.get("signal_type") or "")
    if not sig_mod.is_signal_type(signal_type):
        raise ValidationError(
            f"不认识的信号类型：{signal_type!r}",
            field="signal_type",
            allowed_range=" / ".join(vocab.SIGNAL_TYPES),
        )
    item_id = _int(payload, "item_id")
    occurred_at = _int(payload, "occurred_at", default=now)
    if occurred_at > now:
        raise ValidationError(
            "occurred_at 不能晚于当前时刻",
            field="occurred_at",
            allowed_range="不晚于当前时刻",
        )
    client_event_id = str(payload.get("client_event_id") or "").strip()
    if not client_event_id:
        raise ValidationError("client_event_id 不能为空", field="client_event_id")

    existing = deps.signals.signal_by_client_event_id(client_event_id)
    if existing is not None:
        return _receipt(existing, deduped=True, item_state=None)

    item = deps.items.item_detail(item_id)
    if item is None or bool(getattr(item, "deleted", False)):
        raise NotFound(f"这条内容已被删除或不存在，反馈未记录：{item_id}")

    recent = _merge_recent(deps, item_id, signal_type, now - RECENT_WINDOW)
    if recent is not None:
        return _receipt(recent, deduped=True, item_state=None)

    sources = []
    try:
        sources = deps.items.sources_of(item_id)
    except Exception:
        sources = []
    signal_id = _new_signal_id()
    evidence = sig_mod.derive_evidence(
        sig_mod.Signal(
            signal_id=signal_id,
            client_event_id=client_event_id,
            item_id=item_id,
            signal_type=signal_type,
            occurred_at=occurred_at,
            surface=str(payload.get("source_surface") or vocab.Surface.RECOMMEND.value),
            reason_code=payload.get("reason_code"),
            old_kind=payload.get("old_kind"),
            new_kind=payload.get("new_kind"),
            duration_ms=_int(payload, "duration_ms", default=0) or 0,
            terms=tuple(str(t) for t in (payload.get("terms") or ())),
            revocable=signal_type
            in {
                vocab.SignalType.INTERESTED.value,
                vocab.SignalType.NOT_INTERESTED.value,
                vocab.SignalType.LATER.value,
                vocab.SignalType.READ.value,
                vocab.SignalType.DELETE.value,
                vocab.SignalType.KIND_CHANGE.value,
            },
        ),
        item=item,
        sources=sources,
        now=now,
        window_days=int(settings.candidate_window_days),
        known_names=tuple(deps.config.nicknames()),
        known_kinds=tuple(str(c.slug) for c in deps.config.categories().categories),
    )

    current_states = deps.signals.dimension_state()
    states = fold_evidence_into_states(current_states, evidence, now=now)
    stats = stats_from_states(
        states, now=now, config=deps.config, overrides=deps.signals.overrides()
    )

    signal_record = {
        "signal_id": signal_id,
        "client_event_id": client_event_id,
        "item_id": item_id,
        "signal_type": signal_type,
        "occurred_at": occurred_at,
        "source_surface": str(payload.get("source_surface") or "recommend"),
        "reason_code": payload.get("reason_code"),
        "old_kind": payload.get("old_kind"),
        "new_kind": payload.get("new_kind"),
        "duration_ms": _int(payload, "duration_ms", default=0) or 0,
        "revocable": signal_type
        in {
            vocab.SignalType.INTERESTED.value,
            vocab.SignalType.NOT_INTERESTED.value,
            vocab.SignalType.LATER.value,
            vocab.SignalType.READ.value,
            vocab.SignalType.DELETE.value,
            vocab.SignalType.KIND_CHANGE.value,
        },
        "revoked": False,
        "revoked_at": None,
        "item_invalidated": False,
    }

    profile = None
    rows: list[dict] = []
    if evidence:
        version = deps.signals.next_profile_version()
        status = profile_status(stats)
        total = 0
        try:
            total = int(deps.reader.metrics_snapshot(since=0)["signals_total"]) + 1
        except Exception:
            total = 1
        profile = {
            "profile_version": version,
            "generated_at": now,
            "status": status,
            "signal_count": total,
            "decay_half_life_days": 30,
            "used_model": False,
            "model_endpoint_class": None,
            "model_failure_code": None,
        }
        rows = profile_dimension_rows(stats, version=version)

    existing_states = deps.signals.item_states([item_id])
    item_state = existing_states.get(item_id)
    projected = dict(
        item_state
        or {
            "item_id": item_id,
            "read_at": None,
            "read_surface": None,
            "snoozed_until": None,
            "blocked_until": None,
            "block_reason": None,
            "updated_at": now,
        }
    )
    if signal_type == vocab.SignalType.READ.value:
        projected["read_at"] = now
        projected["read_surface"] = signal_record["source_surface"]
    elif signal_type == vocab.SignalType.LATER.value:
        projected["snoozed_until"] = occurred_at + 86400
    elif signal_type == vocab.SignalType.NOT_INTERESTED.value:
        projected["blocked_until"] = occurred_at + int(settings.block_days) * 86400
        projected["block_reason"] = payload.get("reason_code")
    projected["updated_at"] = now
    needs_state = item_state is not None or signal_type in {
        vocab.SignalType.READ.value,
        vocab.SignalType.LATER.value,
        vocab.SignalType.NOT_INTERESTED.value,
    }

    deps.signals.record_signal(
        signal_record,
        evidence,
        states if evidence else [],
        profile,
        rows,
        projected if needs_state else None,
    )
    return _receipt(
        signal_record, deduped=False, item_state=projected if needs_state else None
    )


def revoke(deps: Any, signal_id: str) -> dict:
    """撤销一条反馈/删除信号；已撤销返回 200 + already_revoked。"""
    now = deps.clock.now()
    settings, _ = set_uc.current(deps)
    found = deps.reader.signal_by_id(str(signal_id))
    if found is None:
        raise NotFound(f"没有这条信号：{signal_id}")
    if int(found.get("revoked") or 0):
        return {"revoked": False, "already_revoked": True, "signal_id": str(signal_id)}
    if not int(found.get("revocable") or 0):
        raise ValidationError("这条信号不可撤销", field="signal_id")

    evidence = deps.signals.dimensions_of_signal(str(signal_id))
    negated = [
        {
            "dimension_type": e["dimension_type"],
            "dimension_key": e["dimension_key"],
            "weight": -float(e["weight"]),
            "evidence_class": e["evidence_class"],
        }
        for e in evidence
    ]
    states = fold_evidence_into_states(deps.signals.dimension_state(), negated, now=now)
    stats = stats_from_states(
        states, now=now, config=deps.config, overrides=deps.signals.overrides()
    )
    version = deps.signals.next_profile_version()
    profile = {
        "profile_version": version,
        "generated_at": now,
        "status": profile_status(stats),
        "signal_count": 0,
        "decay_half_life_days": 30,
        "used_model": False,
        "model_endpoint_class": None,
        "model_failure_code": None,
    }
    try:
        profile["signal_count"] = int(
            deps.reader.metrics_snapshot(since=0)["signals_total"]
        )
    except Exception:
        profile["signal_count"] = 0
    rows = profile_dimension_rows(stats, version=version)

    remaining = [
        s
        for s in deps.signals.signals_for_item(int(found["item_id"]))
        if not int(s.get("revoked") or 0) and s["signal_id"] != signal_id
    ]
    item_state = _project_state(
        remaining,
        item_id=int(found["item_id"]),
        now=now,
        block_days=int(settings.block_days),
    )
    ok = deps.signals.revoke_signal(
        str(signal_id),
        now=now,
        states=states,
        profile=profile,
        profile_dimensions=rows,
        item_state=item_state,
    )
    if not ok:
        return {"revoked": False, "already_revoked": True, "signal_id": str(signal_id)}
    return {"revoked": True, "already_revoked": False, "signal_id": str(signal_id)}
