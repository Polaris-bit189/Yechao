"""「今天要做」—— 把当天的条目与课表筛出来。

## 这一层不取「现在」

和 `domain/days.py` 同一条纪律：今天是几号是**外部输入**。这里只拿
`day_start` / `day_end`，算「哪些条目的行动时刻落在这个窗口里」。
调用方（用例层）从时钟拿到窗口再传进来。

## 行动时刻是哪一刻

`Item` 上有两个时间：

  · `start_ts` —— 活动**开始**的时刻（到场类条目用）
  · `deadline_ts` —— 截止时刻（待办类条目用）

判据按**读者要做什么**分，与 `categories.py` 同一套语义：

  · `attend`（要到场）—— 先看开始时刻，没有才回落到截止日；
  · `todo`（要办手续）—— 先看截止日，没有才回落到开始时刻。

※ 只看**已核验**的字段（`*_supported`）。源文里没依据的时刻已经被闸门
清成 `None`，这里不再猜。

## 为什么只留 todo / attend

「待做栏」的语义是**读者今天要动手的事**。`know` 是知道就行、`claim` 是
核对/认领、`trade` 是交易、`recruit` 是招聘 —— 它们不进这条栏。类目可能
被用户改名，所以调用方要先把别名解析成**有效类目**再传进来；本模块不读
配置。
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import Iterable

from yechao.domain.conflicts import Course
from yechao.domain.models import Item

#: 行动时刻的两种来源。给前端决定显示「开始」还是「截止」。
ACTION_START = "start"
ACTION_DEADLINE = "deadline"

#: 进「待做栏」的类目闭集。
ACTIONABLE_KINDS: frozenset[str] = frozenset({"todo", "attend"})


@dataclass(frozen=True)
class TodayEntry:
    """一条今天要行动的条目，以及它为什么进这条栏。"""

    item: Item
    #: 别名解析后的**有效类目**（`todo` / `attend`）。
    kind: str
    #: 决定它落在哪一天的**行动时刻**（Unix 秒）。
    action_ts: int
    #: `start` / `deadline`。
    action: str


def action_ts_for(item: Item, *, kind: str | None = None) -> tuple[int, str] | None:
    """这条条目的行动时刻。`None` = 它不该进待做栏。

    ※ `kind` 允许调用方传入**别名解析后**的有效类目；不传就用 `item.kind`。
    """
    effective = item.kind if kind is None else kind
    if effective not in ACTIONABLE_KINDS:
        return None

    start = item.start_ts if item.start_supported else None
    deadline = item.deadline_ts if item.deadline_supported else None

    if effective == "attend":
        if start is not None:
            return start, ACTION_START
        if deadline is not None:
            return deadline, ACTION_DEADLINE
        return None

    # todo：先看截止日。
    if deadline is not None:
        return deadline, ACTION_DEADLINE
    if start is not None:
        return start, ACTION_START
    return None


def entries_for_day(items_with_kinds: Iterable[tuple[Item, str]]) -> list[TodayEntry]:
    """筛出今天的行动条目，按行动时刻排序。

    `items_with_kinds` 的每个元素是 `(条目, 有效类目)`。调用方负责把类目
    别名解析掉。

    ※ 同一个 `item_id` 只出现一次：窗口查询是并集，一条同时有开始时刻和
    截止日的条目只会因为两个条件都命中而出现一次，但这里仍然兜一层。
    """
    seen: set[int] = set()
    out: list[TodayEntry] = []
    for item, kind in items_with_kinds:
        if item.item_id in seen:
            continue
        hit = action_ts_for(item, kind=kind)
        if hit is None:
            continue
        seen.add(item.item_id)
        ts, action = hit
        out.append(TodayEntry(item=item, kind=kind, action_ts=ts, action=action))

    # attend 在前：同一时刻，到场类比待办类更需要「动身」。
    out.sort(
        key=lambda e: (
            e.action_ts,
            0 if e.kind == "attend" else 1,
            e.item.item_id,
        )
    )
    return out


def courses_for_day(
    courses: Iterable[Course], *, day_start: int, day_end: int
) -> list[Course]:
    """落在这一天的课，裁剪到当天窗口。

    ※ 跨午夜的课会被裁成当天的部分：待做栏显示的是「今天这一段」，
    不是「这节课一共多长」。
    """
    out: list[Course] = []
    for c in courses:
        if c.start >= day_end or c.end <= day_start:
            continue
        out.append(
            dataclasses.replace(
                c,
                start=max(c.start, day_start),
                end=min(c.end, day_end),
            )
        )
    out.sort(key=lambda c: (c.start, c.label))
    return out
