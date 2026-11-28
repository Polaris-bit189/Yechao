"""手工待办的用例 —— 校验、落库、软删。

※ 手工待办**不过抽取/核验闸门**（它没有源文），但它的时间/时长/归属日
仍要校验。校验放在 `ManualTask.__post_init__`，用例层只做输入归一化。
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import Any

from yechao.domain.errors import ValidationError
from yechao.domain.manual import (
    MAX_DURATION_SECONDS,
    MIN_DURATION_SECONDS,
    ManualTask,
)


@dataclass(frozen=True)
class ManualDeps:
    store: Any  # ManualTaskRepository
    clock: Any  # SystemClock / FixedClock


def create_manual_task(
    deps: ManualDeps,
    *,
    title: str,
    duration_minutes: int | float,
    place: str | None = None,
    detail: str | None = None,
    deadline_ts: int | None = None,
    day: str | None = None,
) -> ManualTask:
    selected = (day or deps.clock.today()).strip()
    try:
        seconds = int(round(float(duration_minutes) * 60))
    except (TypeError, ValueError):
        raise ValidationError("预计时长必须是数字（分钟）", field="duration_minutes") from None
    if not (MIN_DURATION_SECONDS <= seconds <= MAX_DURATION_SECONDS):
        raise ValidationError(
            f"预计时长必须在 {MIN_DURATION_SECONDS // 60} 分钟到 "
            f"{MAX_DURATION_SECONDS // 3600} 小时之间",
            field="duration_minutes",
        )

    if deadline_ts is not None:
        try:
            deadline_ts = int(deadline_ts)
        except (TypeError, ValueError):
            raise ValidationError("截止时间必须是 Unix 秒", field="deadline_ts") from None
        since, until = deps.clock.range_of_day(selected)
        if not (since <= deadline_ts < until):
            raise ValidationError(
                "截止时间必须落在这一天之内", field="deadline_ts"
            )

    task = ManualTask(
        task_id=0,
        day=selected,
        title=(title or "").strip(),
        detail=(detail or "").strip() or None,
        place=(place or "").strip() or None,
        deadline_ts=deadline_ts,
        duration_seconds=seconds,
        created_at=deps.clock.now(),
    )
    task_id = deps.store.insert_manual_task(task)
    return dataclasses.replace(task, task_id=int(task_id))


def list_manual_tasks(deps: ManualDeps, day: str) -> list[ManualTask]:
    return list(deps.store.manual_tasks_for_day(day))


def delete_manual_task(deps: ManualDeps, task_id: int) -> bool:
    return bool(
        deps.store.soft_delete_manual_task(
            int(task_id), actor="web", ts=deps.clock.now()
        )
    )
