"""「今天要做」的筛选判据。

这个文件钉三件事：

  1. **行动时刻按类目选**：`attend` 先看开始时刻，`todo` 先看截止日。
  2. **只看已核验的字段**：`*_supported` 为假时，那个时间不存在。
  3. **课表按本地日裁剪**：跨午夜的课只显示当天那一段。

※ 所有时间都是本文件自己编的整数；不依赖「跑用例的那一刻」。
"""

from __future__ import annotations

from yechao.domain.conflicts import Course
from yechao.domain.models import Item
from yechao.domain.today import (
    ACTION_DEADLINE,
    ACTION_START,
    action_ts_for,
    courses_for_day,
    entries_for_day,
)


def _item(
    item_id: int,
    kind: str,
    *,
    start_ts: int | None = None,
    deadline_ts: int | None = None,
    place: str | None = None,
    start_supported: bool | None = None,
    deadline_supported: bool | None = None,
) -> Item:
    if start_supported is None:
        start_supported = start_ts is not None
    if deadline_supported is None:
        deadline_supported = deadline_ts is not None
    return Item(
        item_id=item_id,
        kind=kind,
        kind_label=kind,
        title=f"条目{item_id}",
        detail=None,
        event_ts=0,
        deadline_ts=deadline_ts,
        group_id=1,
        group_name="群1",
        actor=None,
        actor_account=None,
        place=place,
        amount=None,
        start_ts=start_ts,
        start_supported=start_supported,
        deadline_supported=deadline_supported,
    )


# ── 行动时刻 ────────────────────────────────────────────────────────


def test_attend_优先取开始时刻() -> None:
    it = _item(1, "attend", start_ts=2_000, deadline_ts=9_000)
    assert action_ts_for(it) == (2_000, ACTION_START)


def test_todo_优先取截止日() -> None:
    it = _item(1, "todo", start_ts=2_000, deadline_ts=9_000)
    assert action_ts_for(it) == (9_000, ACTION_DEADLINE)


def test_attend_没有开始时刻时回落到截止日() -> None:
    it = _item(1, "attend", deadline_ts=9_000)
    assert action_ts_for(it) == (9_000, ACTION_DEADLINE)


def test_todo_没有截止日时回落到开始时刻() -> None:
    it = _item(1, "todo", start_ts=2_000)
    assert action_ts_for(it) == (2_000, ACTION_START)


def test_未核验的字段不算行动时刻() -> None:
    """源文里没依据的时刻已经被闸门清掉；这里再看一遍旗标。"""
    it = _item(
        1,
        "attend",
        start_ts=2_000,
        start_supported=False,
        deadline_ts=9_000,
        deadline_supported=False,
    )
    assert action_ts_for(it) is None


def test_非行动类目不进待做栏() -> None:
    for kind in ("know", "claim", "trade", "recruit"):
        it = _item(1, kind, deadline_ts=9_000)
        assert action_ts_for(it) is None


def test_显式传入有效类目时以它为谁() -> None:
    """别名解析后的类目由调用方传入；不能再看 `item.kind`。"""
    it = _item(1, "know", deadline_ts=9_000)
    assert action_ts_for(it, kind="todo") == (9_000, ACTION_DEADLINE)


# ── 排序与去重 ──────────────────────────────────────────────────────


def test_同一时刻_attend_排在_todo_前面() -> None:
    todo = _item(2, "todo", deadline_ts=5_000)
    attend = _item(1, "attend", start_ts=5_000)
    assert [e.item.item_id for e in entries_for_day([(todo, "todo"), (attend, "attend")])] == [
        1,
        2,
    ]


def test_同一条目只出现一次() -> None:
    it = _item(1, "attend", start_ts=5_000, deadline_ts=9_000)
    assert len(entries_for_day([(it, "attend"), (it, "attend")])) == 1


def test_没有行动时刻的条目被跳过() -> None:
    it = _item(1, "attend")
    assert entries_for_day([(it, "attend")]) == []


# ── 课表 ────────────────────────────────────────────────────────────


def test_课表只取当天并裁剪跨午夜() -> None:
    day_start, day_end = 1_000, 2_000
    courses = [
        Course("昨天", 500, 1_200),
        Course("跨午夜", 1_800, 2_500),
        Course("明天", 2_500, 3_000),
    ]
    got = courses_for_day(courses, day_start=day_start, day_end=day_end)
    assert [c.label for c in got] == ["昨天", "跨午夜"]
    assert got[0].start == 1_000
    assert got[1].end == 2_000


def test_课表按开始时刻排序且保留地点() -> None:
    courses = [
        Course("后", 2_000, 2_900, "教三"),
        Course("前", 1_000, 1_900, None),
    ]
    got = courses_for_day(courses, day_start=1_000, day_end=3_000)
    assert [c.label for c in got] == ["前", "后"]
    assert got[1].place == "教三"
