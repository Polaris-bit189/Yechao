"""今日路线用例 —— 预览（零出网）→ 确认 → 出网排路线。

## 出网边界靠「形状」守，不靠纪律

本模块能交给地图适配器的只有两样东西：

  · `MapProvider.geocode(query)` —— `query` 是**脱敏后的地点文本**；
  · `MapProvider.travel_matrix(points)` —— `points` 是**坐标**。

`RouteDeps` 里没有 `title/detail/actor/group_name/reason` 可以传；适配器
也没有接收它们的参数。时间、紧急度只在本模块里参与排序，不出网。

## 预览与确认

`preview_route` **零出网**：它只算候选、脱敏地点、fingerprint，并把
「将要发送的地点」原样列出来给用户看。`plan_route` 要求：
`confirmed=True` 且 fingerprint 与重新计算的一致 —— 否则 409，不调用地图。

## 失败

地图服务失败抛 `MapError`（入口层 424）；固定块地点查不到 → `blocked`；
弹性待办查不到 → `unplaced(geocode_failed)`。**不退回直线距离**。
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any

from yechao.application import today as today_uc
from yechao.domain import routing
from yechao.domain.conflicts import ASSUMED_DURATION_MINUTES
from yechao.domain.days import deadline_level
from yechao.domain.errors import MapError, NotWired, StalePlan, ValidationError
from yechao.domain.scrub import scrub

#: 地点文本上限。超过就不发 —— 一条几百字的地点不是地名。
MAX_PLACE_CHARS = 120

#: 路线从本地早上 8 点起算；除非第一件固定安排更早。
ROUTE_START_SECONDS = 8 * 3600

#: URL/邮箱出现在地点里 ⇒ 不发。地址里不该有这些东西。
_UNSAFE_PLACE = re.compile(
    r"(https?://|www\.|\b[\w.+-]+@[\w.-]+\.\w+)", re.IGNORECASE
)

_BLOCK_TEXT = {
    "course_table_unreadable": "课表还没导入或读不出来；先导入课表再规划。",
    "fixed_conflict": "固定安排时间重叠；系统不替你取舍。",
    "no_stops": "今天没有可排的固定安排或待办。",
    "no_places": "候选条目都没有地点，无法规划路线。",
    "too_many_places": "地点太多，超过一次规划的上限。",
}

_OUTBOUND_FIELDS = ["脱敏后的地点文字", "坐标"]
_LOCAL_ONLY_FIELDS = ["时间", "紧急度"]
_NEVER_SENT_FIELDS = ["标题", "详情", "人物", "群名", "原因"]

_HASH = hashlib.sha256


@dataclass(frozen=True)
class RouteDeps:
    today: Any  # today_uc.TodayDeps
    map: Any  # MapProvider | None
    audit: Any  # EgressAudit
    max_places: int = 20


@dataclass
class _Built:
    fixed: list[routing.FixedBlock] = field(default_factory=list)
    flexible: list[routing.FlexibleTask] = field(default_factory=list)
    pre_unplaced: list[routing.Unplaced] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    queries: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    names_checked: int = 0
    num_placeholders: int = 0
    name_placeholders: int = 0


def preview_route(deps: RouteDeps, day: str | None = None) -> dict[str, Any]:
    if deps.map is None:
        raise NotWired(
            "地图功能没启用。要规划路线，请在 config/settings.toml 里配 [map]，"
            "或把 `enabled` 设回 true。"
        )
    plan = today_uc.build_today(deps.today, day)
    built = _build(deps, plan)
    blocked = _blocked_reasons(plan, built)
    if len(built.flexible) > routing.MAX_FLEXIBLE_TASKS:
        raise ValidationError(
            f"一次最多排 {routing.MAX_FLEXIBLE_TASKS} 个弹性待办，"
            f"现在是 {len(built.flexible)} 个。请先拆小范围。"
        )
    if len(built.queries) > deps.max_places:
        raise ValidationError(
            f"一次最多规划 {deps.max_places} 个地点，现在是 {len(built.queries)} 个。"
        )

    ready = not blocked
    return {
        "day": plan.day,
        "ready": ready,
        "needs_confirmation": ready,
        "provider": deps.map.name,
        "fingerprint": _fingerprint(plan.day, built, plan),
        "outbound_queries": list(built.queries) if ready else [],
        "counts": dict(built.counts),
        "estimate": {
            "geocode_requests": len(built.queries),
            "matrix_requests": 1 if len(built.queries) >= 2 else 0,
        },
        "blocked": blocked,
        "blocked_text": [_BLOCK_TEXT.get(b, b) for b in blocked],
        "warnings": list(built.warnings),
        "outbound_fields": _OUTBOUND_FIELDS,
        "local_only_fields": _LOCAL_ONLY_FIELDS,
        "never_sent_fields": _NEVER_SENT_FIELDS,
    }


def plan_route(
    deps: RouteDeps,
    *,
    day: str | None = None,
    fingerprint: str,
    confirmed: bool,
) -> dict[str, Any]:
    if not confirmed:
        raise ValidationError(
            "规划路线会让地点离开本机；必须先看预览并显式确认。",
            field="confirm",
        )
    if deps.map is None:
        raise NotWired("地图功能没启用。")

    plan = today_uc.build_today(deps.today, day)
    built = _build(deps, plan)
    if _fingerprint(plan.day, built, plan) != (fingerprint or ""):
        raise StalePlan()

    blocked = _blocked_reasons(plan, built)
    if blocked:
        return _blocked_result(plan, built, blocked)

    fixed, flexible, pre_unplaced = built.fixed, built.flexible, built.pre_unplaced
    coords: dict[str, tuple[float, float]] = {}
    cached = 0
    attempted: list[str] = []
    try:
        for query in built.queries:
            try:
                hit = deps.map.geocode(query, write_cache=True)
            except MapError:
                attempted.append(query)
                raise
            if hit is None:
                continue
            coords[query] = (float(hit["lat"]), float(hit["lon"]))
            if hit.get("cached"):
                cached += 1
            else:
                attempted.append(query)
    finally:
        if attempted:
            _audit_geocode(deps, plan.day, attempted, built)

    # 固定块查不到坐标：不编路线，直接 blocked；固定块仍然列出来。
    fixed_failed = [b.key for b in fixed if b.place and b.place not in coords]
    warnings = list(built.warnings)
    if fixed_failed:
        warnings.append(
            f"有 {len(fixed_failed)} 个固定安排的地点查不到坐标，行程无法计算。"
        )
        result = _blocked_result(plan, built, ["geocode_failed"], extra_warnings=warnings)
        result["stops"] = [_stop_out(s) for s in [_fixed_stop(b) for b in fixed]]
        return result

    # 弹性待办查不到坐标：只把它标为 unplaced，不影响其它任务。
    good_flexible: list[routing.FlexibleTask] = []
    for task in flexible:
        if task.place and task.place not in coords:
            pre_unplaced.append(
                routing.Unplaced(
                    task.key, task.label, routing.GEOCODE_FAILED,
                    "地图里找不到这个地点",
                )
            )
        else:
            good_flexible.append(task)

    used = _used_places(fixed, good_flexible, coords)
    matrix = routing.TravelMatrix(values={})
    matrix_called = False
    if len(used) >= 2:
        points = [coords[q] for q in used]
        data = deps.map.travel_matrix(points, write_cache=True)
        matrix_called = True
        matrix = _matrix_from(used, data)
        if not data.get("cached"):
            _audit_matrix(deps, plan.day, used, coords)

    # 路线从 08:00 起算（除非第一件事更早）—— 避免把待办排到半夜。
    first_start = min(
        (b.start for b in fixed),
        default=plan.since + ROUTE_START_SECONDS,
    )
    day_start = max(
        plan.since,
        min(plan.since + ROUTE_START_SECONDS, first_start),
    )
    domain_plan = routing.solve_route(
        day_start=day_start,
        day_end=plan.until,
        fixed=fixed,
        flexible=good_flexible,
        matrix=matrix,
    )

    unplaced = tuple(pre_unplaced) + domain_plan.unplaced
    status = domain_plan.status
    if unplaced and status == routing.STATUS_OK:
        status = routing.STATUS_PARTIAL
    if fixed_failed:
        status = routing.STATUS_BLOCKED

    return {
        "day": plan.day,
        "provider": deps.map.name,
        "status": status,
        "stops": [_stop_out(s) for s in domain_plan.stops],
        "unplaced": [_unplaced_out(u) for u in unplaced],
        "warnings": list(domain_plan.warnings) + warnings,
        "summary": {
            "scheduled": len(domain_plan.stops),
            "unplaced": len(unplaced),
            "travel_seconds": domain_plan.total_travel_seconds,
            "travel_meters": domain_plan.total_travel_meters,
            "cached": cached,
            "matrix_called": matrix_called,
        },
        "notice": (
            "抽出来的待办按 30 分钟估算；手工待办按你填的时长。时间与紧急度只在本机参与排序。"
            "出网的只有脱敏后的地点文字与坐标。"
        ),
    }


# ── 候选 ────────────────────────────────────────────────────────────


def _build(deps: RouteDeps, plan: today_uc.TodayPlan) -> _Built:
    names = list(deps.today.config.nicknames())
    built = _Built()
    built.names_checked = len(names)

    def safe(place: str | None) -> tuple[str | None, str | None]:
        if not place or not place.strip():
            return None, routing.NO_PLACE
        text, report = scrub(place, names)
        built.num_placeholders += report.num_placeholders
        built.name_placeholders += report.name_placeholders
        text = text.strip()
        if not text:
            return None, routing.UNSAFE_PLACE
        if len(text) > MAX_PLACE_CHARS or _UNSAFE_PLACE.search(text):
            return None, routing.UNSAFE_PLACE
        return text, None

    excluded = set(plan.excluded)
    for i, course in enumerate(plan.courses):
        key = f"course:{i}:{course.start}"
        if key in excluded:
            continue
        place, reason = safe(course.place)
        if reason:
            built.warnings.append(f"课「{course.label}」没有可用地点，行程未计。")
        else:
            built.queries.append(place)
        built.fixed.append(
            routing.FixedBlock(
                key=key, kind="course", label=course.label, place=place,
                start=course.start, end=course.end,
            )
        )

    folded = set(plan.duplicates)
    entries = [e for e in plan.entries if e.item.item_id not in folded]
    now = deps.today.clock.now()
    for entry in entries:
        item = entry.item
        key = f"item:{item.item_id}"
        if key in excluded:
            continue
        place, reason = safe(item.place)
        if reason:
            built.pre_unplaced.append(
                routing.Unplaced(
                    key, item.title, reason,
                    "这条没有可用地点，不参与路线",
                )
            )
            built.counts["without_place"] = built.counts.get("without_place", 0) + 1
            continue
        built.queries.append(place)

        if entry.kind == "attend" and entry.action == "start":
            built.fixed.append(
                routing.FixedBlock(
                    key=key, kind="attend", label=item.title, place=place,
                    start=entry.action_ts,
                    end=entry.action_ts + ASSUMED_DURATION_MINUTES * 60,
                )
            )
        else:
            urgency = deadline_level(
                deps.today.clock.days_apart(entry.action_ts, now)
            )
            built.flexible.append(
                routing.FlexibleTask(
                    key=key, label=item.title, place=place,
                    deadline=entry.action_ts, urgency=urgency,
                )
            )

    for task in plan.manual_tasks:
        key = f"manual:{task.task_id}"
        if key in excluded:
            continue
        place, reason = safe(task.place)
        if reason:
            built.pre_unplaced.append(
                routing.Unplaced(
                    key, task.title, reason,
                    "这条手工待办没有可用地点，不参与路线",
                )
            )
            built.counts["without_place"] = built.counts.get("without_place", 0) + 1
            continue
        built.queries.append(place)
        deadline = task.deadline_ts or plan.until
        urgency = deadline_level(deps.today.clock.days_apart(deadline, now))
        built.flexible.append(
            routing.FlexibleTask(
                key=key,
                label=task.title,
                place=place,
                deadline=deadline,
                duration_seconds=task.duration_seconds,
                urgency=urgency,
                kind="manual",
            )
        )

    entry_ids = {e.item.item_id for e in entries}
    for item in plan.favorites:
        if item.item_id in entry_ids:
            continue
        key = f"item:{item.item_id}"
        if key in excluded:
            continue
        place, reason = safe(item.place)
        if reason:
            built.pre_unplaced.append(
                routing.Unplaced(
                    key, item.title, reason,
                    "这条收藏没有可用地点，不参与路线",
                )
            )
            built.counts["without_place"] = built.counts.get("without_place", 0) + 1
            continue
        built.queries.append(place)
        if item.start_ts is not None and item.start_supported:
            built.fixed.append(
                routing.FixedBlock(
                    key=key, kind="attend", label=item.title, place=place,
                    start=item.start_ts,
                    end=item.start_ts + ASSUMED_DURATION_MINUTES * 60,
                )
            )
        else:
            deadline = (
                item.deadline_ts
                if item.deadline_ts is not None and item.deadline_supported
                else plan.until
            )
            urgency = deadline_level(
                deps.today.clock.days_apart(deadline, now)
            )
            built.flexible.append(
                routing.FlexibleTask(
                    key=key, label=item.title, place=place,
                    deadline=deadline, urgency=urgency,
                )
            )

    built.queries = sorted(set(q for q in built.queries if q))
    built.counts["fixed"] = len(built.fixed)
    built.counts["flexible"] = len(built.flexible)
    built.counts["manual"] = len(plan.manual_tasks)
    built.counts["favorites"] = len(plan.favorites)
    return built


def _blocked_reasons(plan: today_uc.TodayPlan, built: _Built) -> list[str]:
    out: list[str] = []
    if plan.courses_error:
        out.append("course_table_unreadable")
    if routing.fixed_conflicts(built.fixed):
        out.append("fixed_conflict")
    if not built.fixed and not built.flexible and not built.pre_unplaced:
        out.append("no_stops")
    elif not built.queries:
        out.append("no_places")
    return out


def _fingerprint(day: str, built: _Built, plan: Any) -> str:
    payload = {
        "day": day,
        "fixed": [
            [b.key, b.kind, b.label, b.place, b.start, b.end]
            for b in built.fixed
        ],
        "flexible": [
            [t.key, t.label, t.place, t.deadline] for t in built.flexible
        ],
        "unplaced": [[u.key, u.reason] for u in built.pre_unplaced],
        "manual": [
            [t.task_id, t.title, t.place, t.deadline_ts, t.duration_seconds]
            for t in plan.manual_tasks
        ],
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return _HASH(raw.encode("utf-8")).hexdigest()[:16]


def _used_places(
    fixed: list[routing.FixedBlock],
    flexible: list[routing.FlexibleTask],
    coords: dict[str, tuple[float, float]],
) -> list[str]:
    out: list[str] = []
    for b in fixed:
        if b.place and b.place in coords and b.place not in out:
            out.append(b.place)
    for t in flexible:
        if t.place and t.place in coords and t.place not in out:
            out.append(t.place)
    return out


def _matrix_from(
    used: list[str], data: dict[str, Any]
) -> routing.TravelMatrix:
    values: dict[tuple[str, str], routing.Travel] = {}
    durations = data.get("durations") or []
    distances = data.get("distances") or []
    for i, a in enumerate(used):
        for j, b in enumerate(used):
            try:
                seconds = durations[i][j]
                meters = distances[i][j]
            except (IndexError, TypeError):
                continue
            if seconds is None or meters is None:
                continue
            values[(a, b)] = routing.Travel(
                seconds=int(seconds), meters=int(meters)
            )
    return routing.TravelMatrix(values=values)


# ── 审计 ────────────────────────────────────────────────────────────


def _audit_geocode(
    deps: RouteDeps, day: str, queries: list[str], built: _Built
) -> None:
    text = "|".join(queries)
    deps.audit.record({
        "surface": "map_geocode",
        "day": day,
        "messages": len(queries),
        "chars": len(text),
        "sha256": _HASH(text.encode("utf-8")).hexdigest()[:16],
        "names_checked": built.names_checked,
        "num_placeholders": built.num_placeholders,
        "name_placeholders": built.name_placeholders,
    })


def _audit_matrix(
    deps: RouteDeps,
    day: str,
    used: list[str],
    coords: dict[str, tuple[float, float]],
) -> None:
    text = "|".join(f"{coords[q][0]:.6f},{coords[q][1]:.6f}" for q in used)
    deps.audit.record({
        "surface": "map_route",
        "day": day,
        "messages": 1,
        "chars": 0,
        "sha256": _HASH(text.encode("utf-8")).hexdigest()[:16],
        "names_checked": 0,
        "num_placeholders": 0,
        "name_placeholders": 0,
    })


# ── 输出形状 ────────────────────────────────────────────────────────


def _fixed_stop(b: routing.FixedBlock) -> routing.ScheduledStop:
    return routing.ScheduledStop(
        key=b.key, kind=b.kind, label=b.label, place=b.place,
        start=b.start, end=b.end, fixed=True,
    )


def _stop_out(s: routing.ScheduledStop) -> dict[str, Any]:
    return {
        "key": s.key,
        "kind": s.kind,
        "label": s.label,
        "place": s.place,
        "start": s.start,
        "end": s.end,
        "fixed": s.fixed,
        "deadline": s.deadline,
        "urgency": s.urgency,
        "travel_seconds": s.travel_seconds,
        "travel_meters": s.travel_meters,
    }


def _unplaced_out(u: routing.Unplaced) -> dict[str, Any]:
    return {
        "key": u.key,
        "label": u.label,
        "reason": u.reason,
        "detail": u.detail,
    }


def _blocked_result(
    plan: today_uc.TodayPlan,
    built: _Built,
    blocked: list[str],
    *,
    extra_warnings: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "day": plan.day,
        "provider": "",
        "status": routing.STATUS_BLOCKED,
        "stops": [],
        "unplaced": [_unplaced_out(u) for u in built.pre_unplaced],
        "warnings": list(built.warnings) + list(extra_warnings or []),
        "blocked": blocked,
        "blocked_text": [_BLOCK_TEXT.get(b, b) for b in blocked],
        "summary": {
            "scheduled": 0,
            "unplaced": len(built.pre_unplaced),
            "travel_seconds": 0,
            "travel_meters": 0,
            "cached": 0,
            "matrix_called": False,
        },
    }
