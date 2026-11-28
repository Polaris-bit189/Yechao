"""「今天要做」的用例 —— 取窗口、解析类目、折叠重复、算冲突。

## 为什么不能复用 `/api/calendar`

那个端点底层是 `items_with_deadline()`，只查 `deadline_ts IS NOT NULL`。
「今天下午三点在某地集合」这类**只有开始时刻、没有截止日**的到场条目
会被漏掉 —— 而它恰恰是待做栏最该显示的一条。

## 课表读不出来时

`courses is None` = 文件不在或读坏。`courses_error` 会带一句人话；
`course_conflicts` 也返回 `[{"error": ...}]`，不把「不知道」说成「没有课」。
"""

from __future__ import annotations

import dataclasses
import re
from dataclasses import dataclass, field
from typing import Any

from yechao.domain.categories import apply_aliases, resolve_kind
from yechao.domain.conflicts import (
    course_conflicts,
    find_conflicts,
    find_duplicates,
)
from yechao.domain.errors import ValidationError
from yechao.domain.today import TodayEntry, courses_for_day, entries_for_day

_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True)
class TodayDeps:
    items: Any  # ItemRepository（只读连接）
    config: Any  # ConfigStore
    courses: Any  # list[Course] | None
    clock: Any  # SystemClock / FixedClock
    #: 手工待办仓储（只读连接）。`None` = 没有接（测试/旧装配）。
    manual: Any = None
    #: 收藏 / 移出安排仓储（只读连接）。
    favorites: Any = None
    exclusions: Any = None


@dataclass(frozen=True)
class TodayPlan:
    day: str
    since: int
    until: int
    entries: list[TodayEntry]
    courses: list[Any]
    courses_error: str | None
    duplicates: dict[int, int]
    conflicts: list[Any]
    course_conflicts: list[Any]
    manual_tasks: list[Any] = field(default_factory=list)
    favorites: list[Any] = field(default_factory=list)
    excluded: set[str] = field(default_factory=set)


def build_today(deps: TodayDeps, day: str | None = None) -> TodayPlan:
    chosen = (day or deps.clock.today()).strip()
    if not _DAY_RE.match(chosen):
        raise ValidationError(
            f"day 必须是 YYYY-MM-DD（现在写的是 {day!r}）", field="day"
        )
    try:
        since, until = deps.clock.range_of_day(chosen)
    except ValueError:
        raise ValidationError(f"day 不是一个真实日期：{day!r}", field="day") from None

    cats = deps.config.categories()
    cat_map = cats.by_slug()
    rows = deps.items.items_in_window(since=since, until=until)

    pairs: list[tuple[Any, str]] = []
    for row in rows:
        eff = resolve_kind(apply_aliases(row.kind, cats.aliases), cat_map)[1]
        pairs.append((row, eff))

    entries = entries_for_day(pairs)
    # 折叠判据看的是**有效类目**：用户改名之后，旧 slug 与新 slug 是同一类。
    effective = [dataclasses.replace(e.item, kind=e.kind) for e in entries]
    duplicates = find_duplicates(effective)
    visible = [e for e in entries if e.item.item_id not in duplicates]

    conflicts = find_conflicts(
        [dataclasses.replace(e.item, kind=e.kind) for e in visible if e.kind == "attend"]
    )

    if deps.courses is None:
        courses: list[Any] = []
        courses_error: str | None = "课表还没导入，或文件读不出来"
    else:
        courses = courses_for_day(deps.courses, day_start=since, day_end=until)
        courses_error = None

    cc = course_conflicts(
        [dataclasses.replace(e.item, kind=e.kind) for e in visible],
        deps.courses,
    )

    manual_tasks: list[Any] = []
    if deps.manual is not None:
        manual_tasks = list(deps.manual.manual_tasks_for_day(chosen))

    excluded = (
        set(deps.exclusions.excluded_for_day(chosen))
        if deps.exclusions is not None
        else set()
    )
    favorites: list[Any] = []
    if deps.favorites is not None:
        for row in deps.favorites.favorites_for_day(chosen):
            item = deps.items.item_detail(int(row["item_id"]))
            if item is None or getattr(item, "deleted", False):
                continue
            if f"item:{item.item_id}" in excluded:
                continue
            favorites.append(item)

    return TodayPlan(
        day=chosen,
        since=since,
        until=until,
        entries=entries,
        courses=courses,
        courses_error=courses_error,
        duplicates=duplicates,
        conflicts=conflicts,
        course_conflicts=cc,
        manual_tasks=manual_tasks,
        favorites=favorites,
        excluded=excluded,
    )
