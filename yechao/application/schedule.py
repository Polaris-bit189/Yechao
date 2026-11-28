"""收藏与「移出今日安排」的用例。

## 收藏落在哪一天

条目自己有开始时刻/截止日时，收藏落在**它自己的那个本地日**；两者都没有
就落在收藏当天。这样「收藏明天的讲座」不会挤进今天的路线，而「收藏一条
没有时间的通知」仍然能在今天看到它。

## 移出安排

`item:` / `course:` 写入按天的排除记录；`manual:` 直接软删手工待办。
源条目本身**不删** —— 移出的只是「这一天不再排它」。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from yechao.domain.errors import NotFound, ValidationError


@dataclass(frozen=True)
class ScheduleDeps:
    store: Any  # 写连接：收藏、排除、手工待办软删
    reader: Any  # 只读连接：读收藏
    items: Any  # 只读仓储：按 id 取条目
    clock: Any


def add_favorite(deps: ScheduleDeps, item_id: int) -> dict[str, Any]:
    item = deps.items.item_detail(int(item_id))
    if item is None or getattr(item, "deleted", False):
        raise NotFound(f"没有这条条目：{item_id}")
    day = _day_for(item, deps.clock)
    deps.store.add_favorite(int(item_id), day, deps.clock.now())
    # 重新收藏应当把它从「移出今日安排」里恢复回来。
    deps.store.remove_exclusion(day, f"item:{int(item_id)}")
    return {"item_id": int(item_id), "day": day}


def remove_favorite(deps: ScheduleDeps, item_id: int) -> bool:
    return bool(deps.store.remove_favorite(int(item_id)))


def favorite_item_ids(deps: ScheduleDeps) -> set[int]:
    return set(deps.reader.favorite_item_ids())


def favorites_for_day(deps: ScheduleDeps, day: str) -> list[Any]:
    rows = deps.reader.favorites_for_day(day)
    out: list[Any] = []
    for row in rows:
        item = deps.items.item_detail(int(row["item_id"]))
        if item is not None and not getattr(item, "deleted", False):
            out.append(item)
    return out


def exclude_from_schedule(deps: ScheduleDeps, day: str, ref_key: str) -> dict[str, Any]:
    try:
        deps.clock.range_of_day(day)
    except ValueError:
        raise ValidationError(f"day 不是一个真实日期：{day!r}", field="day") from None

    key = (ref_key or "").strip()
    if key.startswith("manual:"):
        try:
            task_id = int(key.split(":", 1)[1])
        except ValueError:
            raise ValidationError("manual key 里的编号不是数字", field="key") from None
        deps.store.soft_delete_manual_task(
            task_id, actor="web", ts=deps.clock.now()
        )
        return {"excluded": True, "key": key}

    if key.startswith("item:"):
        try:
            item_id = int(key.split(":", 1)[1])
        except ValueError:
            raise ValidationError("item key 里的编号不是数字", field="key") from None
        deps.store.exclude_from_schedule(day, key, deps.clock.now())
        deps.store.remove_favorite(item_id)
        return {"excluded": True, "key": key}

    if key.startswith("course:"):
        deps.store.exclude_from_schedule(day, key, deps.clock.now())
        return {"excluded": True, "key": key}

    raise ValidationError(
        "只认识 item: / course: / manual: 开头的安排 key", field="key"
    )


def _day_for(item: Any, clock: Any) -> str:
    if item.start_ts is not None and item.start_supported:
        return clock.day_of(item.start_ts)
    if item.deadline_ts is not None and item.deadline_supported:
        return clock.day_of(item.deadline_ts)
    return clock.today()
