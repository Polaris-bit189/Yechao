"""手工待办用例 —— 输入归一化、时长/截止校验、软删。"""

from __future__ import annotations

import pytest

from yechao.application.manual import (
    ManualDeps,
    create_manual_task,
    delete_manual_task,
    list_manual_tasks,
)
from yechao.domain.errors import ValidationError
from yechao.domain.manual import ManualTask
from yechao.infrastructure.runtime.clock import FixedClock

DAY = "2026-11-04"


class _Store:
    def __init__(self) -> None:
        self.rows: list[ManualTask] = []
        self.deleted: set[int] = set()
        self.next_id = 1

    def insert_manual_task(self, task: ManualTask) -> int:
        tid = self.next_id
        self.next_id += 1
        self.rows.append(
            ManualTask(**{**task.__dict__, "task_id": tid})
        )
        return tid

    def manual_tasks_for_day(self, day: str) -> list[ManualTask]:
        return [t for t in self.rows if t.day == day and t.task_id not in self.deleted]

    def soft_delete_manual_task(self, task_id: int, *, actor: str = "", ts: int = 0) -> bool:
        if task_id in self.deleted or not any(t.task_id == task_id for t in self.rows):
            return False
        self.deleted.add(task_id)
        return True


def _deps() -> tuple[ManualDeps, _Store, int]:
    clock = FixedClock(ts=0)
    since, _ = clock.range_of_day(DAY)
    clock.set(since + 9 * 3600)
    store = _Store()
    return ManualDeps(store=store, clock=clock), store, since


def test_创建时归一化并落成秒() -> None:
    deps, store, since = _deps()
    task = create_manual_task(
        deps,
        title="  取快递 ",
        duration_minutes=45,
        place=" 菜鸟驿站 ",
        deadline_ts=since + 17 * 3600,
        day=DAY,
    )
    assert task.task_id == 1
    assert task.title == "取快递"
    assert task.place == "菜鸟驿站"
    assert task.duration_seconds == 45 * 60
    assert store.rows[0].deadline_ts == since + 17 * 3600


def test_不填截止时间也可以() -> None:
    deps, _, _ = _deps()
    task = create_manual_task(deps, title="写周报", duration_minutes=30, day=DAY)
    assert task.deadline_ts is None


def test_时长越界拒绝() -> None:
    deps, _, _ = _deps()
    with pytest.raises(ValidationError):
        create_manual_task(deps, title="A", duration_minutes=0, day=DAY)
    with pytest.raises(ValidationError):
        create_manual_task(deps, title="A", duration_minutes=24 * 60 + 1, day=DAY)


def test_截止时间不在当天拒绝() -> None:
    deps, _, since = _deps()
    with pytest.raises(ValidationError):
        create_manual_task(
            deps,
            title="A",
            duration_minutes=30,
            deadline_ts=since + 24 * 3600,
            day=DAY,
        )


def test_标题不能为空() -> None:
    deps, _, _ = _deps()
    with pytest.raises(ValidationError):
        create_manual_task(deps, title="   ", duration_minutes=30, day=DAY)


def test_列表与删除() -> None:
    deps, _, _ = _deps()
    task = create_manual_task(deps, title="A", duration_minutes=30, day=DAY)
    assert [t.task_id for t in list_manual_tasks(deps, DAY)] == [task.task_id]
    assert delete_manual_task(deps, task.task_id) is True
    assert list_manual_tasks(deps, DAY) == []
    assert delete_manual_task(deps, task.task_id) is False
