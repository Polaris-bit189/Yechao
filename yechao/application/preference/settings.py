"""偏好设置的读取、写入与个性化控制。"""

from __future__ import annotations

from typing import Any

from yechao.domain.errors import PreferenceValidationError
from yechao.domain.preference import vocab
from yechao.domain.preference.settings import PreferenceSettings

from .common import group_labels, person_labels, category_labels

DISABLE_CONFIRM = "关闭个性化"
ENABLE_CONFIRM = "开启个性化"
RESET_CONFIRM = "清空画像"
PAUSE_DAYS = (7, 30)


def _protocol_version(deps: Any) -> str:
    try:
        return str(deps.protocol.detail().get("version") or "")
    except Exception:
        return ""


def current(deps: Any) -> tuple[PreferenceSettings, str | None]:
    """当前设置 + 提示文案。

    ※ GET 不允许写主库，所以到期的暂停只在这里**视为已恢复**并给出
    提示；真正的落盘发生在下一次设置写入或控制操作里。
    """
    settings = deps.config.preference()
    now = deps.clock.now()
    notice = None
    if settings.source == vocab.SettingsSource.BUILTIN.value:
        notice = "当前使用内置默认设置"
    if settings.paused_until and int(settings.paused_until) <= now:
        settings = settings.with_updates(paused_until=0)
        notice = "个性化已恢复"
    return settings, notice


def save(deps: Any, settings: PreferenceSettings) -> PreferenceSettings:
    deps.config.set_preference(settings)
    return settings


def update(deps: Any, payload: Any) -> tuple[PreferenceSettings, str | None]:
    """归一化写入；未知键与越界值都回 400。"""
    if not isinstance(payload, dict):
        raise PreferenceValidationError("偏好设置必须是一张表")
    current_settings, notice = current(deps)
    merged = current_settings.to_mapping()
    merged.update(payload)

    if (
        payload.get("model_analysis")
        and str(
            payload.get("model_endpoint_class")
            or merged.get("model_endpoint_class")
            or ""
        )
        == vocab.EndpointClass.CLOUD.value
        and not merged.get("model_confirmed_at")
    ):
        raise PreferenceValidationError(
            "首次允许云端模型分析需要二次确认",
            field="model_confirmed_at",
            allowed_range="提供确认时间（Unix 秒）",
        )
    if payload.get("paused_until") and int(payload["paused_until"]) <= deps.clock.now():
        raise PreferenceValidationError(
            "paused_until 必须是未来时刻",
            field="paused_until",
            allowed_range="0 或未来的 Unix 秒",
        )

    settings = PreferenceSettings.from_mapping(merged).with_updates(
        source=vocab.SettingsSource.USER.value
    )
    save(deps, settings)

    at = deps.clock.now()
    if current_settings.enabled and not settings.enabled:
        deps.signals.append_action(vocab.ActionType.DISABLE.value, at=at, result="ok")
    if not current_settings.enabled and settings.enabled:
        deps.signals.append_action(vocab.ActionType.ENABLE.value, at=at, result="ok")
    if settings.paused_until and int(settings.paused_until) > at:
        deps.signals.append_action(vocab.ActionType.PAUSE.value, at=at, result="ok")
    if settings.model_analysis and not current_settings.model_analysis:
        deps.signals.append_action(
            vocab.ActionType.MODEL_ALLOW.value,
            at=at,
            result="ok",
            detail_code=settings.model_endpoint_class,
        )
    return settings, notice


def control(deps: Any, payload: Any) -> dict:
    action = str(payload.get("action") or "")
    confirm = str(payload.get("confirm") or "")
    settings, _ = current(deps)
    now = deps.clock.now()

    if action == "pause":
        days = payload.get("days")
        if days not in PAUSE_DAYS:
            raise PreferenceValidationError(
                "暂停只允许 7 或 30 天",
                field="days",
                allowed_range="7 | 30",
            )
        until = now + int(days) * 86400
        settings = settings.with_updates(paused_until=until)
        settings = settings.with_updates(source=vocab.SettingsSource.USER.value)
        save(deps, settings)
        deps.signals.append_action(
            vocab.ActionType.PAUSE.value,
            at=now,
            result="ok",
            detail_code=str(days),
        )
        return {
            "ok": True,
            "action": "pause",
            "effective_at": now,
            "paused_until": until,
        }

    if action == "resume":
        settings = settings.with_updates(paused_until=0)
        settings = settings.with_updates(source=vocab.SettingsSource.USER.value)
        save(deps, settings)
        deps.signals.append_action(vocab.ActionType.RESUME.value, at=now, result="ok")
        return {"ok": True, "action": "resume", "effective_at": now, "paused_until": 0}

    if action in ("disable", "enable"):
        expected = DISABLE_CONFIRM if action == "disable" else ENABLE_CONFIRM
        if confirm != expected:
            raise PreferenceValidationError(
                f"确认口令必须逐字是「{expected}」",
                field="confirm",
                allowed_range=expected,
            )
        settings = settings.with_updates(enabled=(action == "enable"))
        settings = settings.with_updates(source=vocab.SettingsSource.USER.value)
        save(deps, settings)
        deps.signals.append_action(
            vocab.ActionType.DISABLE.value
            if action == "disable"
            else vocab.ActionType.ENABLE.value,
            at=now,
            result="ok",
        )
        return {
            "ok": True,
            "action": action,
            "effective_at": now,
            "enabled": settings.enabled,
        }

    raise PreferenceValidationError(
        "不认识的个性化控制动作",
        field="action",
        allowed_range="pause | resume | disable | enable",
    )


def accept_consent(deps: Any, payload: Any) -> dict:
    """接受偏好隐私协议；版本必须与页面回显逐字一致。"""
    version = str(payload.get("version") or "")
    current_version = _protocol_version(deps)
    if not current_version:
        raise PreferenceValidationError("偏好隐私协议正文读不出来")
    if version != current_version:
        raise PreferenceValidationError(
            f"协议版本已变化：当前是 {current_version}，你读到的是 {version}。"
            "请刷新页面后重新阅读并同意。",
            field="version",
            allowed_range=current_version,
        )
    settings, _ = current(deps)
    save(
        deps,
        settings.with_updates(
            accepted_privacy_version=version,
            source=vocab.SettingsSource.USER.value,
        ),
    )
    return {"recorded": True, "version": version, "accepted_at": deps.clock.now()}


def set_override(deps: Any, payload: Any) -> dict:
    dtype = str(payload.get("dimension_type") or "")
    key = str(payload.get("dimension_key") or "")
    direction = str(payload.get("direction") or "")
    if dtype not in vocab.DIMENSION_TYPES:
        raise PreferenceValidationError(
            "未知维度类型",
            field="dimension_type",
            allowed_range=" / ".join(vocab.DIMENSION_TYPES),
        )
    if not key:
        raise PreferenceValidationError("维度键不能为空", field="dimension_key")
    if direction not in tuple(x.value for x in vocab.OverrideDirection):
        raise PreferenceValidationError(
            "未知覆盖方向", field="direction", allowed_range="boost / reduce / block"
        )
    now = deps.clock.now()
    expires = None
    if direction == vocab.OverrideDirection.BLOCK.value:
        days = payload.get("days", 7)
        if days not in PAUSE_DAYS:
            raise PreferenceValidationError(
                "屏蔽只允许 7 或 30 天", field="days", allowed_range="7 | 30"
            )
        expires = now + int(days) * 86400
    deps.signals.set_override(
        {
            "dimension_type": dtype,
            "dimension_key": key,
            "direction": direction,
            "set_at": now,
            "expires_at": expires,
        }
    )
    return {
        "ok": True,
        "override": {
            "type": dtype,
            "key": key,
            "direction": direction,
            "expires_at": expires,
        },
    }


def revoke_override(deps: Any, override_id: int) -> dict:
    ok = deps.signals.revoke_override(override_id, now=deps.clock.now())
    if not ok:
        raise PreferenceValidationError("这条覆盖已经撤销过", field="override_id")
    return {"ok": True, "override_id": int(override_id)}


def export(deps: Any) -> dict:
    """只导出维度类型、档位、置信度、证据数与会话设置，不含文本键。"""
    profile = deps.reader.active_profile()
    settings, _ = current(deps)
    rows = (
        deps.reader.profile_dimensions(int(profile["profile_version"]))
        if profile
        else []
    )
    dimensions = [
        {
            "type": str(r["dimension_type"]),
            "band": str(r["band"]),
            "confidence": str(r["confidence"]),
            "evidence_count": int(r["learning_count"] or 0)
            + int(r["explicit_count"] or 0),
        }
        for r in rows
        if str(r["dimension_key"] or "") != ""
    ]
    return {
        "exported_at": deps.clock.now(),
        "privacy_note": "不含原文与个人信息",
        "profile": None
        if profile is None
        else {
            "profile_version": int(profile["profile_version"]),
            "status": str(profile["status"]),
            "generated_at": int(profile["generated_at"]),
        },
        "dimensions": dimensions,
        "settings": {
            "enabled": settings.enabled,
            "exploration_ratio": float(settings.exploration_ratio),
            "block_days": int(settings.block_days),
            "candidate_window_days": int(settings.candidate_window_days),
            "page_size": int(settings.page_size),
        },
        "empty_reason": None if profile else "no_profile",
    }


def import_pack(deps: Any, payload: Any) -> dict:
    """只合并设置；未知设置原样保留并提示，不导入信号明细。"""
    body = (
        payload.get("settings")
        if isinstance(payload, dict) and "settings" in payload
        else payload
    )
    if not isinstance(body, dict):
        raise PreferenceValidationError("导入包里的设置必须是一张表")
    warnings: list[str] = []
    allowed = set(PreferenceSettings().to_mapping())
    merged = current(deps)[0].to_mapping()
    for key, value in body.items():
        if key in allowed:
            merged[key] = value
        else:
            warnings.append(f"保留了未知设置键：{key}")
    settings = PreferenceSettings.from_mapping(merged)
    save(deps, settings.with_updates(source=vocab.SettingsSource.IMPORTED.value))
    return {"applied": True, "warnings": warnings}


def profile_view(deps: Any) -> dict:
    """偏好面板与隐私页共用的画像摘要。"""
    profile = deps.reader.active_profile()
    settings, notice = current(deps)
    now = deps.clock.now()
    if profile is None:
        return {
            "profile_version": 0,
            "generated_at": 0,
            "status": vocab.ProfileStatus.COLD_START.value,
            "signal_count": 0,
            "decay_half_life_days": 30,
            "used_model": False,
            "model_endpoint_class": None,
            "model_failure_code": None,
            "dimensions": [],
            "status_text": "个性化尚未生效",
            "defaults_notice": notice,
        }
    rows = deps.reader.profile_dimensions(int(profile["profile_version"]))
    labels_kind = category_labels(deps.config)
    labels_group = group_labels(deps.config)
    labels_person = person_labels(deps.config)
    out = []
    for row in rows:
        if str(row["dimension_key"] or "") == "":
            continue
        dtype = str(row["dimension_type"])
        key = str(row["dimension_key"])
        if dtype == vocab.DimensionType.KIND.value:
            label = labels_kind.get(key, key)
        elif dtype == vocab.DimensionType.GROUP.value:
            label = (
                labels_group.get(int(key[2:]), f"群{key[2:]}")
                if key.startswith("g:")
                else key
            )
        elif dtype == vocab.DimensionType.ACTOR.value:
            label = labels_person.get(int(key), "某成员")
        elif dtype == vocab.DimensionType.CONTENT_FORM.value:
            label = vocab.CONTENT_FORM_LABELS.get(key, key)
        elif dtype == vocab.DimensionType.RECENCY.value:
            label = vocab.RECENCY_LABEL
        else:
            label = key
        out.append(
            {
                "type": dtype,
                "label": label,
                "band": str(row["band"]),
                "confidence": str(row["confidence"]),
                "learning_count": int(row["learning_count"] or 0),
                "explicit_count": int(row["explicit_count"] or 0),
                "last_evidence_at": int(row["last_evidence_at"] or 0),
                "manual_override": row["manual_override"],
            }
        )
    status = str(profile["status"])
    status_text = {
        vocab.ProfileStatus.COLD_START.value: "个性化尚未生效",
        vocab.ProfileStatus.ACCUMULATING.value: "正在积累偏好",
        vocab.ProfileStatus.READY.value: "个性化已生效",
    }.get(status, status)
    return {
        "profile_version": int(profile["profile_version"]),
        "generated_at": int(profile["generated_at"]),
        "status": status,
        "signal_count": int(profile["signal_count"] or 0),
        "decay_half_life_days": int(profile["decay_half_life_days"] or 30),
        "used_model": bool(profile["used_model"]),
        "model_endpoint_class": profile["model_endpoint_class"],
        "model_failure_code": profile["model_failure_code"],
        "dimensions": out,
        "status_text": status_text,
        "defaults_notice": notice,
    }
