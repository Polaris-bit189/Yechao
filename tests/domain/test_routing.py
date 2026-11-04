"""路线编排的确定性判据。

这里钉的是「排不出来时怎么办」：

  · 固定块撞车 → `blocked`，固定块照样列出来，不替用户选；
  · 没地点 / 没行程 → `unplaced`，不按直线距离编一个数；
  · 输入顺序不影响结果；
  · 超过 8 个弹性待办直接拒绝，不静默截断。

时间都是本文件自己编的整数；不依赖当前时刻，也不发网络请求。
"""

from __future__ import annotations

import pytest

from yechao.domain.routing import (
    AFTER_DEADLINE,
    ESTIMATED_TASK_SECONDS,
    FIXED_CONFLICT,
    MAX_FLEXIBLE_TASKS,
    NO_FREE_WINDOW,
    NO_PLACE,
    STATUS_BLOCKED,
    STATUS_OK,
    STATUS_PARTIAL,
    FixedBlock,
    FlexibleTask,
    Travel,
    TravelMatrix,
    fixed_conflicts,
    free_windows,
    solve_route,
)

DAY_START = 0
DAY_END = 24 * 3600


def _matrix(**pairs: tuple[int, int] | int) -> TravelMatrix:
    """`A_B=300` 或 `A_B=(300, 500)` 造一段行程。"""
    values: dict[tuple[str, str], Travel] = {}
    for key, val in pairs.items():
        a, b = key.split("_")
        if isinstance(val, int):
            val = (val, val)
        values[(a, b)] = Travel(seconds=val[0], meters=val[1])
    return TravelMatrix(values=values)


def _course(key: str, start: int, end: int, place: str | None = "A") -> FixedBlock:
    return FixedBlock(
        key=key, kind="course", label=f"课{key}", place=place, start=start, end=end
    )


def _task(
    key: str,
    deadline: int,
    place: str | None = "C",
    *,
    duration: int = ESTIMATED_TASK_SECONDS,
) -> FlexibleTask:
    return FlexibleTask(
        key=key, label=f"待办{key}", place=place, deadline=deadline, duration_seconds=duration
    )


# ── 固定块 ──────────────────────────────────────────────────────────


def test_固定块重叠会被报出来() -> None:
    a = _course("a", 36_000, 39_600)
    b = _course("b", 37_800, 41_400)
    assert fixed_conflicts([a, b]) == [(a, b)]


def test_固定块不重叠时不报() -> None:
    assert fixed_conflicts([_course("a", 1, 10), _course("b", 10, 20)]) == []


def test_空档按时间顺序且能覆盖首尾() -> None:
    blocks = [_course("a", 36_000, 39_600), _course("b", 50_400, 54_000)]
    windows = free_windows(blocks, day_start=DAY_START, day_end=DAY_END)
    assert [(w.start, w.end) for w in windows] == [
        (0, 36_000),
        (39_600, 50_400),
        (54_000, DAY_END),
    ]
    assert windows[0].next_fixed is blocks[0]
    assert windows[-1].next_fixed is None


# ── 排序 ────────────────────────────────────────────────────────────


def test_固定块撞车时状态为_blocked_且固定块仍然列出() -> None:
    plan = solve_route(
        day_start=DAY_START,
        day_end=DAY_END,
        fixed=[
            _course("a", 36_000, 39_600),
            _course("b", 37_800, 41_400),
        ],
        flexible=[],
        matrix=_matrix(A_A=0),
    )
    assert plan.status == STATUS_BLOCKED
    assert [s.key for s in plan.stops] == ["a", "b"]
    assert plan.unplaced[0].reason == FIXED_CONFLICT


def test_没有弹性任务时输出固定时间线() -> None:
    plan = solve_route(
        day_start=DAY_START,
        day_end=DAY_END,
        fixed=[_course("a", 36_000, 39_600, "A"), _course("b", 50_400, 54_000, "B")],
        flexible=[],
        matrix=_matrix(A_B=600),
    )
    assert plan.status == STATUS_OK
    assert [s.key for s in plan.stops] == ["a", "b"]
    assert plan.stops[1].travel_seconds == 600
    assert plan.total_travel_seconds == 600


def test_弹性任务被塞进课间空档() -> None:
    plan = solve_route(
        day_start=DAY_START,
        day_end=DAY_END,
        fixed=[_course("a", 36_000, 39_600, "A"), _course("b", 50_400, 54_000, "B")],
        flexible=[_task("t", 43_200, "C")],
        matrix=_matrix(A_C=300, C_B=300, A_B=600),
    )
    assert plan.status == STATUS_OK
    assert [s.key for s in plan.stops] == ["a", "t", "b"]
    todo = plan.stops[1]
    assert todo.start == 39_600 + 300  # 下课后 5 分钟到 C
    assert todo.end == todo.start + ESTIMATED_TASK_SECONDS
    # a → t 300 秒，t → b 300 秒
    assert plan.total_travel_seconds == 600


def test_截止日已过时标记为_after_deadline() -> None:
    plan = solve_route(
        day_start=DAY_START,
        day_end=DAY_END,
        fixed=[],
        flexible=[_task("t", -1, "C")],
        matrix=_matrix(),
    )
    assert plan.status == STATUS_PARTIAL
    assert plan.unplaced[0].reason == AFTER_DEADLINE


def test_没有地点时标记为_no_place() -> None:
    plan = solve_route(
        day_start=DAY_START,
        day_end=DAY_END,
        fixed=[],
        flexible=[_task("t", 9_000, None)],
        matrix=_matrix(),
    )
    assert plan.status == STATUS_PARTIAL
    assert plan.unplaced[0].reason == NO_PLACE


def test_放不进任何空档时标记为_no_free_window() -> None:
    plan = solve_route(
        day_start=DAY_START,
        day_end=DAY_END,
        fixed=[_course("a", 0, DAY_END, "A")],
        flexible=[_task("t", DAY_END - 1, "C")],
        matrix=_matrix(A_C=300),
    )
    assert plan.status == STATUS_PARTIAL
    assert plan.unplaced[0].reason == NO_FREE_WINDOW


def test_同一地点不产生行程() -> None:
    plan = solve_route(
        day_start=DAY_START,
        day_end=DAY_END,
        fixed=[_course("a", 10, 20, "A")],
        flexible=[_task("t", 9_000, "A")],
        matrix=_matrix(),
    )
    assert plan.status == STATUS_OK
    assert plan.stops[1].travel_seconds == 0


def test_输入顺序不影响结果() -> None:
    fixed = [_course("a", 36_000, 39_600, "A"), _course("b", 50_400, 54_000, "B")]
    tasks = [
        _task("t1", 43_000, "C"),
        _task("t2", 43_000, "D"),
    ]
    matrix = _matrix(
        A_C=100, C_D=100, D_C=100, C_B=100, D_B=100, A_D=100, A_B=600
    )
    one = solve_route(
        day_start=DAY_START, day_end=DAY_END, fixed=fixed, flexible=tasks, matrix=matrix
    )
    two = solve_route(
        day_start=DAY_START,
        day_end=DAY_END,
        fixed=list(reversed(fixed)),
        flexible=list(reversed(tasks)),
        matrix=matrix,
    )
    assert [(s.key, s.start) for s in one.stops] == [(s.key, s.start) for s in two.stops]


def test_超过上限直接拒绝() -> None:
    with pytest.raises(ValueError):
        solve_route(
            day_start=DAY_START,
            day_end=DAY_END,
            fixed=[],
            flexible=[
                _task(f"t{i}", 9_000, "C")
                for i in range(MAX_FLEXIBLE_TASKS + 1)
            ],
            matrix=_matrix(),
        )
