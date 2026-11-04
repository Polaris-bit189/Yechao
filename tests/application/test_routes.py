"""路线用例 —— 预览零出网、确认才出网、失败不编路线。"""

from __future__ import annotations

import json

import pytest

from yechao.application.routes import RouteDeps, plan_route, preview_route
from yechao.application.today import TodayDeps
from yechao.domain.categories import default_categories
from yechao.domain.config_models import CategorySet, MapConfig
from yechao.domain.conflicts import Course
from yechao.domain.errors import MapError, NotWired, StalePlan, ValidationError
from yechao.domain.models import Item
from yechao.infrastructure.runtime.clock import FixedClock

DAY = "2026-11-04"


class _Reader:
    def __init__(self, items: list[Item]) -> None:
        self.items = items

    def items_in_window(self, *, since: int, until: int):
        return list(self.items)


class _Config:
    def __init__(self, *, nicknames: list[str] | None = None) -> None:
        self._nicknames = nicknames or []

    def categories(self):
        return CategorySet(categories=default_categories(), aliases={})

    def nicknames(self) -> list[str]:
        return list(self._nicknames)


class _Manual:
    def __init__(self, tasks=None) -> None:
        self.tasks = list(tasks or [])

    def manual_tasks_for_day(self, day: str):
        return list(self.tasks)


class _Map:
    name = "osm"
    cfg = MapConfig(min_interval_seconds=0)

    def __init__(self, *, coords=None, fail: str | None = None) -> None:
        self.coords = coords or {}
        self.fail = fail
        self.calls: list[tuple[str, object]] = []

    def geocode(self, query: str, *, write_cache: bool = True):
        self.calls.append(("geocode", query))
        if self.fail == "geocode":
            raise MapError("地图服务挂了")
        if self.fail == f"geo:{query}":
            return None
        if query not in self.coords:
            return None
        lat, lon = self.coords[query]
        return {"lat": lat, "lon": lon, "cached": False}

    def travel_matrix(self, points, mode: str = "", *, write_cache: bool = True):
        self.calls.append(("matrix", len(points)))
        if self.fail == "matrix":
            raise MapError("矩阵挂了")
        n = len(points)
        zero = [[0 if i == j else 600 for j in range(n)] for i in range(n)]
        return {"durations": zero, "distances": zero, "cached": False}


class _Audit:
    def __init__(self) -> None:
        self.entries: list[dict] = []

    def record(self, entry: dict) -> None:
        self.entries.append(dict(entry))

    def read_all(self):
        return list(self.entries)


def _item(
    item_id: int,
    kind: str,
    title: str,
    *,
    start: int | None = None,
    deadline: int | None = None,
    place: str | None = None,
) -> Item:
    return Item(
        item_id=item_id,
        kind=kind,
        kind_label=kind,
        title=title,
        detail="详情不应出网",
        event_ts=0,
        deadline_ts=deadline,
        group_id=1,
        group_name="群1",
        actor="张三",
        actor_account=101,
        place=place,
        amount=None,
        start_ts=start,
        start_supported=start is not None,
        deadline_supported=deadline is not None,
    )


def _fixed_clock() -> tuple[FixedClock, int, int]:
    clock = FixedClock(ts=0)
    since, until = clock.range_of_day(DAY)
    clock.set(since + 9 * 3600)
    return clock, since, until


def _since() -> int:
    return FixedClock(ts=0).range_of_day(DAY)[0]


def _deps(
    *,
    items: list[Item] | None = None,
    courses: list[Course] | None = None,
    courses_unreadable: bool = False,
    nicknames: list[str] | None = None,
    map_provider=None,
    manual_tasks=None,
) -> tuple[RouteDeps, _Map, _Audit]:
    clock, since, until = _fixed_clock()
    if items is None:
        items = [
            _item(1, "attend", "图书馆集合", start=since + 14 * 3600, place="图书馆门口"),
            _item(2, "todo", "交材料", deadline=since + 17 * 3600, place="教务处"),
        ]
    if courses_unreadable:
        courses = None
    elif courses is None:
        courses = [Course("高等数学", since + 10 * 3600, since + 11 * 3600 + 1800, "教三")]
    if map_provider is None:
        map_provider = _Map(coords={
            "图书馆门口": (39.90, 116.40),
            "教务处": (39.91, 116.41),
            "教三": (39.92, 116.42),
        })
    audit = _Audit()
    today = TodayDeps(
        items=_Reader(items),
        config=_Config(nicknames=nicknames),
        courses=courses,
        clock=clock,
        manual=_Manual(manual_tasks),
    )
    return RouteDeps(today=today, map=map_provider, audit=audit, max_places=20), map_provider, audit


# ── 预览 ────────────────────────────────────────────────────────────


def test_预览零出网并列出将发送的地点() -> None:
    deps, m, audit = _deps()
    out = preview_route(deps)
    assert out["ready"] is True
    assert out["needs_confirmation"] is True
    assert out["provider"] == "osm"
    assert set(out["outbound_queries"]) == {"图书馆门口", "教务处", "教三"}
    assert out["counts"]["fixed"] == 2
    assert out["counts"]["flexible"] == 1
    assert m.calls == []
    assert audit.entries == []


def test_预览把姓名从地点里抹掉() -> None:
    deps, m, _ = _deps(
        items=[
            _item(1, "attend", "找张三", start=_since() + 14 * 3600, place="图书馆门口找张三"),
            _item(2, "attend", "集合", start=_since() + 17 * 3600, place="教务处"),
        ],
        nicknames=["张三"],
    )
    out = preview_route(deps)
    assert out["ready"] is True
    assert all("张三" not in q for q in out["outbound_queries"])
    assert any("张三" not in c[1] for c in m.calls if c[0] == "geocode") or m.calls == []


def test_固定安排撞车时预览不签发确认() -> None:
    deps, m, audit = _deps(
        items=[
            _item(1, "attend", "A", start=_since() + 14 * 3600, place="教务处"),
            _item(2, "attend", "B", start=_since() + 14 * 3600 + 600, place="教三"),
        ],
        courses=[],
    )
    out = preview_route(deps)
    assert out["ready"] is False
    assert out["needs_confirmation"] is False
    assert "fixed_conflict" in out["blocked"]
    assert m.calls == [] and audit.entries == []


def test_课表读不出来时预览阻塞() -> None:
    deps, m, _ = _deps(courses_unreadable=True)
    out = preview_route(deps)
    assert out["ready"] is False
    assert "course_table_unreadable" in out["blocked"]
    assert m.calls == []


def test_地图未启用直接_501() -> None:
    deps, _, _ = _deps()
    deps = RouteDeps(today=deps.today, map=None, audit=deps.audit)
    with pytest.raises(NotWired):
        preview_route(deps)


# ── 确认与执行 ──────────────────────────────────────────────────────


def test_没有确认不调用地图() -> None:
    deps, m, audit = _deps()
    preview = preview_route(deps)
    with pytest.raises(ValidationError):
        plan_route(deps, day=DAY, fingerprint=preview["fingerprint"], confirmed=False)
    assert m.calls == [] and audit.entries == []


def test_fingerprint_不匹配返回_StalePlan() -> None:
    deps, m, audit = _deps()
    preview_route(deps)
    with pytest.raises(StalePlan):
        plan_route(deps, day=DAY, fingerprint="stale", confirmed=True)
    assert m.calls == [] and audit.entries == []


def test_确认后只发脱敏地点与坐标并写审计() -> None:
    deps, m, audit = _deps(nicknames=["张三"])
    preview = preview_route(deps)
    out = plan_route(
        deps, day=DAY, fingerprint=preview["fingerprint"], confirmed=True
    )

    assert out["status"] in ("ok", "partial")
    assert [s["kind"] for s in out["stops"]].count("course") == 1
    assert [s["kind"] for s in out["stops"]].count("attend") == 1
    assert [s["kind"] for s in out["stops"]].count("todo") == 1

    geos = [c[1] for c in m.calls if c[0] == "geocode"]
    assert len(geos) == 3
    assert all(isinstance(q, str) for q in geos)
    assert any(c[0] == "matrix" for c in m.calls)
    # 任何一次调用都不含标题/详情/人物
    blob = json.dumps(m.calls, ensure_ascii=False)
    assert "图书馆集合" not in blob
    assert "详情不应出网" not in blob
    assert "张三" not in blob

    surfaces = {e["surface"] for e in audit.entries}
    assert surfaces == {"map_geocode", "map_route"}
    audit_blob = json.dumps(audit.entries, ensure_ascii=False)
    assert "图书馆门口" not in audit_blob
    assert "39.9" not in audit_blob


def test_固定块地点查不到时_blocked_且不编行程() -> None:
    m = _Map(coords={"教务处": (39.91, 116.41), "教三": (39.92, 116.42)})
    deps, m, audit = _deps(map_provider=m)
    preview = preview_route(deps)
    out = plan_route(
        deps, day=DAY, fingerprint=preview["fingerprint"], confirmed=True
    )
    assert out["status"] == "blocked"
    assert "geocode_failed" in out["blocked"]
    assert all(c[0] != "matrix" for c in m.calls)
    # 出网尝试仍然有审计
    assert audit.entries


def test_地图失败向上抛_MapError() -> None:
    m = _Map(fail="geocode")
    deps, _, audit = _deps(map_provider=m)
    preview = preview_route(deps)
    with pytest.raises(MapError):
        plan_route(
            deps, day=DAY, fingerprint=preview["fingerprint"], confirmed=True
        )
    # 失败的出网也留审计
    assert audit.entries
    assert all("图书馆" not in json.dumps(e, ensure_ascii=False) for e in audit.entries)


def test_没有地点的待办进入_unplaced() -> None:
    deps, _, _ = _deps(
        items=[
            _item(1, "todo", "线上报名", deadline=0, place=None),
            _item(2, "todo", "交材料", deadline=0, place="教务处"),
        ],
        courses=[],
    )
    out = preview_route(deps)
    assert out["counts"]["without_place"] == 1


# ── 手工待办 ────────────────────────────────────────────────────────


def _manual(task_id: int, *, place: str | None = "教务处", duration: int = 60) -> object:
    from yechao.domain.manual import ManualTask

    since = _since()
    return ManualTask(
        task_id=task_id,
        day=DAY,
        title=f"手工{task_id}",
        detail=None,
        place=place,
        deadline_ts=since + 18 * 3600,
        duration_seconds=duration * 60,
        created_at=since,
    )


def test_手工待办按自定义时长排入() -> None:
    deps, _, _ = _deps(
        items=[
            _item(1, "attend", "图书馆集合", start=_since() + 14 * 3600, place="图书馆门口"),
        ],
        manual_tasks=[_manual(7, place="教务处", duration=60)],
    )
    out = preview_route(deps)
    assert out["ready"] is True
    preview = out
    plan = plan_route(deps, day=DAY, fingerprint=preview["fingerprint"], confirmed=True)
    manual = [s for s in plan["stops"] if s["kind"] == "manual"]
    assert len(manual) == 1
    assert manual[0]["end"] - manual[0]["start"] == 60 * 60
    assert manual[0]["label"] == "手工7"


def test_没有地点的手工待办进入_unplaced() -> None:
    deps, _, _ = _deps(
        items=[
            _item(1, "attend", "图书馆集合", start=_since() + 14 * 3600, place="图书馆门口"),
        ],
        manual_tasks=[_manual(8, place=None)],
    )
    out = preview_route(deps)
    assert out["counts"]["manual"] == 1
    assert out["counts"]["without_place"] == 1
