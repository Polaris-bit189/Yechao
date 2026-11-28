"""收藏与移出安排的用例。"""

from __future__ import annotations

import pytest

from yechao.application.schedule import (
    ScheduleDeps,
    add_favorite,
    exclude_from_schedule,
    favorites_for_day,
    remove_favorite,
)
from yechao.domain.errors import NotFound, ValidationError
from yechao.domain.models import Item
from yechao.infrastructure.runtime.clock import FixedClock

DAY = "2026-11-04"


class _Store:
    def __init__(self) -> None:
        self.favs: dict[int, str] = {}
        self.excluded: set[tuple[str, str]] = set()
        self.manual_deleted: list[int] = []

    def add_favorite(self, item_id: int, day: str, created_at: int = 0) -> None:
        self.favs[item_id] = day

    def remove_favorite(self, item_id: int) -> bool:
        return self.favs.pop(item_id, None) is not None

    def favorites_for_day(self, day: str):
        return [
            {"item_id": i, "day": d, "created_at": 0}
            for i, d in self.favs.items()
            if d == day
        ]

    def favorite_item_ids(self):
        return set(self.favs)

    def exclude_from_schedule(self, day: str, ref_key: str, created_at: int = 0) -> None:
        self.excluded.add((day, ref_key))

    def excluded_for_day(self, day: str):
        return {k for d, k in self.excluded if d == day}

    def remove_exclusion(self, day: str, ref_key: str) -> None:
        self.excluded.discard((day, ref_key))

    def soft_delete_manual_task(self, task_id: int, *, actor: str = "", ts: int = 0) -> bool:
        self.manual_deleted.append(task_id)
        return True


class _Items:
    def __init__(self, items: list[Item]) -> None:
        self.items = {i.item_id: i for i in items}

    def item_detail(self, item_id: int):
        return self.items.get(item_id)


def _item(item_id: int, *, start=None, deadline=None, deleted=False) -> Item:
    return Item(
        item_id=item_id, kind="know", kind_label="", title=f"条目{item_id}",
        detail=None, event_ts=0, deadline_ts=deadline, group_id=1, group_name="",
        actor=None, actor_account=None, place=None, amount=None, links=(),
        source_count=0, start_ts=start,
        start_supported=start is not None,
        deadline_supported=deadline is not None,
        deleted=deleted,
    )


def _deps(items: list[Item]) -> tuple[ScheduleDeps, _Store, FixedClock]:
    clock = FixedClock(ts=0)
    clock.set(clock.day_start_from_str(DAY) + 9 * 3600)
    store = _Store()
    return (
        ScheduleDeps(store=store, reader=store, items=_Items(items), clock=clock),
        store,
        clock,
    )


def test_收藏落在条目的行动日() -> None:
    clock = FixedClock(ts=0)
    since, _ = clock.range_of_day(DAY)
    deps, store, _ = _deps([_item(1, start=since + 14 * 3600)])
    out = add_favorite(deps, 1)
    assert out == {"item_id": 1, "day": DAY}
    assert store.favs[1] == DAY


def test_没有时间的条目收藏落在今天() -> None:
    deps, store, _ = _deps([_item(1)])
    add_favorite(deps, 1)
    assert store.favs[1] == DAY


def test_收藏不存在的条目报_NotFound() -> None:
    deps, _, _ = _deps([])
    with pytest.raises(NotFound):
        add_favorite(deps, 99)


def test_按天读取收藏并跳过已删条目() -> None:
    deps, store, _ = _deps([_item(1), _item(2, deleted=True)])
    store.favs[1] = DAY
    store.favs[2] = DAY
    assert [i.item_id for i in favorites_for_day(deps, DAY)] == [1]


def test_取消收藏() -> None:
    deps, store, _ = _deps([_item(1)])
    add_favorite(deps, 1)
    assert remove_favorite(deps, 1) is True
    assert remove_favorite(deps, 1) is False


def test_移出_item_同时取消收藏() -> None:
    deps, store, _ = _deps([_item(1)])
    add_favorite(deps, 1)
    out = exclude_from_schedule(deps, DAY, "item:1")
    assert out["excluded"] is True
    assert ("2026-11-04", "item:1") in store.excluded
    assert store.favs == {}


def test_移出_course_只记排除() -> None:
    deps, store, _ = _deps([])
    exclude_from_schedule(deps, DAY, "course:0:123")
    assert ("2026-11-04", "course:0:123") in store.excluded


def test_移出_manual_软删手工待办() -> None:
    deps, store, _ = _deps([])
    exclude_from_schedule(deps, DAY, "manual:7")
    assert store.manual_deleted == [7]


def test_不认识的_key_报错() -> None:
    deps, _, _ = _deps([])
    with pytest.raises(ValidationError):
        exclude_from_schedule(deps, DAY, "whatever")


def test_重新收藏会清除移出记录() -> None:
    deps, store, _ = _deps([_item(1)])
    add_favorite(deps, 1)
    exclude_from_schedule(deps, DAY, "item:1")
    assert ("2026-11-04", "item:1") in store.excluded
    add_favorite(deps, 1)
    assert ("2026-11-04", "item:1") not in store.excluded
