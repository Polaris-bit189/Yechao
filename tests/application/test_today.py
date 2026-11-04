"""「今天要做」用例 —— 窗口、类目别名、课表缺失与重复折叠。"""

from __future__ import annotations

from yechao.application.today import TodayDeps, build_today
from yechao.domain.categories import default_categories
from yechao.domain.config_models import CategorySet
from yechao.domain.conflicts import Course
from yechao.domain.days import Clock
from yechao.domain.models import Item


class _Reader:
    def __init__(self, items: list[Item]) -> None:
        self.items = items
        self.calls: list[tuple[int, int]] = []

    def items_in_window(self, *, since: int, until: int):
        self.calls.append((since, until))
        return list(self.items)


class _Config:
    def __init__(self, *, aliases: dict[str, str] | None = None) -> None:
        self.aliases = aliases or {}

    def categories(self):
        return CategorySet(categories=default_categories(), aliases=self.aliases)


def _item(
    item_id: int,
    kind: str,
    *,
    start_ts: int | None = None,
    deadline_ts: int | None = None,
    title: str = "",
) -> Item:
    return Item(
        item_id=item_id,
        kind=kind,
        kind_label=kind,
        title=title or f"条目{item_id}",
        detail=None,
        event_ts=0,
        deadline_ts=deadline_ts,
        group_id=1,
        group_name="群1",
        actor=None,
        actor_account=None,
        place=None,
        amount=None,
        start_ts=start_ts,
        start_supported=start_ts is not None,
        deadline_supported=deadline_ts is not None,
    )


def test_只留_todo_与_attend_并按行动时刻排序() -> None:
    day = "2026-11-04"
    clock = Clock()
    since, until = clock.range_of_day(day)
    rows = [
        _item(1, "know", start_ts=since + 10),
        _item(2, "todo", deadline_ts=since + 30),
        _item(3, "attend", start_ts=since + 20),
        _item(4, "claim", deadline_ts=since + 5),
    ]
    plan = build_today(
        TodayDeps(items=_Reader(rows), config=_Config(), courses=None, clock=clock),
        day,
    )
    assert [e.item.item_id for e in plan.entries] == [3, 2]
    assert plan.entries[0].action == "start"
    assert plan.entries[1].action == "deadline"


def test_类目别名生效() -> None:
    day = "2026-11-04"
    clock = Clock()
    since, _ = clock.range_of_day(day)
    rows = [_item(1, "old", deadline_ts=since + 10)]
    plan = build_today(
        TodayDeps(
            items=_Reader(rows),
            config=_Config(aliases={"old": "todo"}),
            courses=None,
            clock=clock,
        ),
        day,
    )
    assert [e.kind for e in plan.entries] == ["todo"]


def test_课表缺失时_courses_error_不是空课表() -> None:
    day = "2026-11-04"
    plan = build_today(
        TodayDeps(items=_Reader([]), config=_Config(), courses=None, clock=Clock()),
        day,
    )
    assert plan.courses == []
    assert plan.courses_error
    assert plan.course_conflicts == [{"error": "课表读不出来，本页不报课冲突"}]


def test_课表按当天裁剪() -> None:
    day = "2026-11-04"
    clock = Clock()
    since, until = clock.range_of_day(day)
    courses = [Course("高数", since + 3600, since + 7200, "教三")]
    plan = build_today(
        TodayDeps(
            items=_Reader([]), config=_Config(), courses=courses, clock=clock
        ),
        day,
    )
    assert plan.courses_error is None
    assert [c.label for c in plan.courses] == ["高数"]


def test_重复条目给出折叠映射() -> None:
    day = "2026-11-04"
    clock = Clock()
    since, _ = clock.range_of_day(day)
    rows = [
        _item(1, "attend", start_ts=since + 10, title="同一个活动"),
        _item(2, "attend", start_ts=since + 20, title="同一个活动"),
    ]
    plan = build_today(
        TodayDeps(items=_Reader(rows), config=_Config(), courses=None, clock=clock),
        day,
    )
    assert plan.duplicates == {2: 1}
