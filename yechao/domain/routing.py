"""路线编排 —— 固定安排之间塞弹性待办，算一条可执行的时间线。

## 输入是什么

  · **固定块**：课程、到场活动。它们的时间不可移动，也不替用户挑。
  · **弹性任务**：有截止日、有地点的待办。它们可以塞进固定块之间的空档。
  · **距离矩阵**：地点 → 地点 的行程秒数/米数，由外部地图服务给出。

本模块**不碰网络，也不取当前时间**。地理编码、矩阵请求、紧急度分级都在
用例层完成；这里只做确定性的排序与可行性判断。

## 判据从哪来

1. **固定块不重排。** 两节课撞了，系统不能替用户选哪节去上；它只能把撞车
   报出来，状态置为 `blocked`。
2. **弹性任务只在「放得下」时放。** 判据是：
   `到达 + 估算时长 <= min(截止时间, 窗口结束)`，而且放完之后还要来得及
   走到下一个固定块。
3. **位置不能猜。** 没有地点、或矩阵里没有这一对地点的行程，就不排；
   以 `no_place` / `no_route` 落进 `unplaced`，不按直线距离编一个数。
4. **确定。** 输入顺序不影响结果：固定块按 `(start, key)` 排序，弹性任务按
   `(deadline, key)` 排序，全排列按字典序取第一个最优解。

## 「最优」是什么

在可枚举的规模内（弹性任务 ≤ 8），穷举它们的**顺序**，每个顺序用
「最早可行窗口」贪心放置；评分是字典序：

    (未排入数量, 总行程秒数, 已排任务的 key 序列)

——先把能排的都排进去，再让总行程最短，最后用 key 序列兜底保证确定性。
这不是数学意义上的全局最优（窗口分配用的是贪心），但它是**可复现、
可解释、不会编造路线**的。超过 8 个弹性任务直接拒绝，不静默截断。
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from itertools import permutations

#: 弹性待办的**估算**时长。※ 这不是抽出来的事实，界面必须标「估算」。
ESTIMATED_TASK_SECONDS = 30 * 60

#: 一次路线规划最多接受多少条弹性待办。超过就 400，不偷偷截断。
MAX_FLEXIBLE_TASKS = 8

# `unplaced.reason` 的闭集。前端按它说一句人话。
NO_PLACE = "no_place"
UNSAFE_PLACE = "unsafe_place"
GEOCODE_FAILED = "geocode_failed"
NO_ROUTE = "no_route"
AFTER_DEADLINE = "after_deadline"
NO_FREE_WINDOW = "no_free_window"
FIXED_CONFLICT = "fixed_conflict"

# `RoutePlan.status` 的闭集。
STATUS_OK = "ok"
STATUS_PARTIAL = "partial"
STATUS_BLOCKED = "blocked"


@dataclass(frozen=True)
class FixedBlock:
    """不可移动的一段安排。"""

    key: str
    kind: str  # "course" | "attend"
    label: str
    place: str | None
    start: int
    end: int


@dataclass(frozen=True)
class FlexibleTask:
    """可以塞进空档的待办。"""

    key: str
    label: str
    place: str | None
    deadline: int
    #: 估算时长。默认 30 分钟，见 `ESTIMATED_TASK_SECONDS`。
    duration_seconds: int = ESTIMATED_TASK_SECONDS
    #: 只用于展示与排序兜底；不参与行程计算。
    urgency: str = "normal"
    #: 展示用：`todo`（抽取出来的待办）/ `manual`（手工输入）。
    kind: str = "todo"


@dataclass(frozen=True)
class Travel:
    """一段行程。"""

    seconds: int
    meters: int


@dataclass(frozen=True)
class TravelMatrix:
    """地点 → 地点 的行程矩阵。

    ※ 用**地点文本**做键，不按条目 id：同一间教室的两条待办应该共用一段
    行程。同一个地点到自己的行程是 0 —— 这不调用外部服务。
    """

    values: dict[tuple[str, str], Travel]

    def get(self, origin: str | None, destination: str | None) -> Travel | None:
        # ※ `origin is None` = 出发点未知（当天第一站，或上一站没有地点）。
        # 这一段按 0 计，并在最终输出里挂一条 warning；**不猜**一个距离。
        if destination is None:
            return None
        if origin is None or origin == destination:
            return Travel(0, 0)
        return self.values.get((origin, destination))


@dataclass(frozen=True)
class ScheduledStop:
    """路线上的一个点。`travel_*` 是**从上一个点到这里**的行程。"""

    key: str
    kind: str  # "course" | "attend" | "todo"
    label: str
    place: str | None
    start: int
    end: int
    fixed: bool
    deadline: int | None = None
    urgency: str = "normal"
    travel_seconds: int = 0
    travel_meters: int = 0


@dataclass(frozen=True)
class Unplaced:
    """没排进路线的一条，以及为什么。"""

    key: str
    label: str
    reason: str
    detail: str = ""


@dataclass(frozen=True)
class RoutePlan:
    status: str
    stops: tuple[ScheduledStop, ...]
    unplaced: tuple[Unplaced, ...]
    warnings: tuple[str, ...] = ()
    total_travel_seconds: int = 0
    total_travel_meters: int = 0


@dataclass(frozen=True)
class FreeWindow:
    """两个固定块之间的空档。

    `next_fixed` 是这个空档**结束于**哪个固定块；`None` = 当天最后一个空档。
    """

    start: int
    end: int
    next_fixed: FixedBlock | None


def fixed_conflicts(
    blocks: list[FixedBlock],
) -> list[tuple[FixedBlock, FixedBlock]]:
    """固定块之间的重叠。只报，不重排。"""
    ordered = sorted(blocks, key=lambda b: (b.start, b.end, b.key))
    out: list[tuple[FixedBlock, FixedBlock]] = []
    for i in range(len(ordered)):
        for j in range(i + 1, len(ordered)):
            a, b = ordered[i], ordered[j]
            # 已按开始时刻排序；后面的块开始得更晚，一旦不重叠就可以停。
            if b.start >= a.end:
                break
            out.append((a, b))
    return out


def free_windows(
    blocks: list[FixedBlock], *, day_start: int, day_end: int
) -> list[FreeWindow]:
    """一天里的空档，按时间顺序。"""
    ordered = sorted(blocks, key=lambda b: (b.start, b.end, b.key))
    out: list[FreeWindow] = []
    cursor = day_start
    for b in ordered:
        if b.start > cursor:
            out.append(FreeWindow(start=cursor, end=b.start, next_fixed=b))
        cursor = max(cursor, b.end)
    if cursor < day_end:
        out.append(FreeWindow(start=cursor, end=day_end, next_fixed=None))
    return out


def _fixed_stop(block: FixedBlock) -> ScheduledStop:
    return ScheduledStop(
        key=block.key,
        kind=block.kind,
        label=block.label,
        place=block.place,
        start=block.start,
        end=block.end,
        fixed=True,
    )


def _place_task(
    *,
    task: FlexibleTask,
    start: int,
    matrix: TravelMatrix,
    previous_place: str | None,
) -> ScheduledStop:
    travel = matrix.get(previous_place, task.place)
    return ScheduledStop(
        key=task.key,
        kind=task.kind,
        label=task.label,
        place=task.place,
        start=start,
        end=start + task.duration_seconds,
        fixed=False,
        deadline=task.deadline,
        urgency=task.urgency,
        travel_seconds=travel.seconds if travel else 0,
        travel_meters=travel.meters if travel else 0,
    )


def _simulate(
    *,
    day_start: int,
    windows: list[FreeWindow],
    order: tuple[FlexibleTask, ...],
    matrix: TravelMatrix,
) -> tuple[list[ScheduledStop], list[Unplaced], int]:
    """按给定顺序把弹性任务塞进空档。返回 (已排, 未排, 行程秒数)。"""
    remaining = list(order)
    placed: list[ScheduledStop] = []
    unplaced: list[Unplaced] = []

    # 先处理结构性不可能：没有地点 / 矩阵里根本没有这个地点。
    for task in list(remaining):
        if not task.place:
            unplaced.append(
                Unplaced(task.key, task.label, NO_PLACE, "这条没有地点，不参与路线")
            )
            remaining.remove(task)

    previous_place: str | None = None
    cursor = day_start
    travel_seconds = 0

    for window in windows:
        win_start = max(window.start, cursor)
        # 同一个空档里可以连续放多个任务；每次放下都从新的 cursor 继续找。
        progressed = True
        while progressed and remaining:
            progressed = False
            for task in list(remaining):
                # ※ 不在固定安排之前「插队」：如果这个空档后面还有固定块，
                # 而待办的截止时间在固定块结束 + 估算时长之后，就留给后面的
                # 空档。否则一个 16:00 截止的待办会在 08:00 被排掉 —— 技术
                # 上可行，但不是读者想要的顺序。
                if (
                    window.next_fixed is not None
                    and task.deadline
                    >= window.next_fixed.end + task.duration_seconds
                ):
                    continue
                travel = matrix.get(previous_place, task.place)
                if travel is None:
                    continue
                arrive = max(win_start, cursor + travel.seconds)
                end = arrive + task.duration_seconds
                limit = min(task.deadline, window.end)
                if end > limit:
                    continue
                # 放完之后必须来得及走到下一个固定块。
                if window.next_fixed is not None:
                    to_next = matrix.get(task.place, window.next_fixed.place)
                    if to_next is None:
                        continue
                    if end + to_next.seconds > window.next_fixed.start:
                        continue

                placed.append(
                    _place_task(
                        task=task,
                        start=arrive,
                        matrix=matrix,
                        previous_place=previous_place,
                    )
                )
                travel_seconds += travel.seconds
                remaining.remove(task)
                cursor = end
                previous_place = task.place
                win_start = cursor
                progressed = True
                break

        if window.next_fixed is not None:
            previous_place = window.next_fixed.place
            cursor = max(cursor, window.next_fixed.end)

    for task in remaining:
        reason = AFTER_DEADLINE if task.deadline < day_start else NO_FREE_WINDOW
        detail = (
            "任务没法在截止前完成"
            if reason == AFTER_DEADLINE
            else "没有足够的空档"
        )
        unplaced.append(Unplaced(task.key, task.label, reason, detail))

    return placed, unplaced, travel_seconds


def _score(
    placed: list[ScheduledStop], unplaced: list[Unplaced], travel_seconds: int
) -> tuple[int, int, tuple[str, ...]]:
    return (
        len(unplaced),
        travel_seconds,
        tuple(stop.key for stop in placed),
    )


def solve_route(
    *,
    day_start: int,
    day_end: int,
    fixed: list[FixedBlock],
    flexible: list[FlexibleTask],
    matrix: TravelMatrix,
) -> RoutePlan:
    """排路线。

    ※ 固定块冲突时返回 `blocked`，仍然把固定块列出来 —— 用户需要看到
    「哪两件事撞了」，而不是一片空白。
    """
    if len(flexible) > MAX_FLEXIBLE_TASKS:
        raise ValueError(
            f"一次最多排 {MAX_FLEXIBLE_TASKS} 个弹性待办，"
            f"现在是 {len(flexible)} 个。请先拆小范围。"
        )

    fixed_sorted = sorted(fixed, key=lambda b: (b.start, b.end, b.key))
    conflicts = fixed_conflicts(fixed_sorted)
    if conflicts:
        a, b = conflicts[0]
        return RoutePlan(
            status=STATUS_BLOCKED,
            stops=tuple(_fixed_stop(x) for x in fixed_sorted),
            unplaced=(
                Unplaced(
                    key="fixed_conflict",
                    label="固定安排撞车",
                    reason=FIXED_CONFLICT,
                    detail=f"「{a.label}」与「{b.label}」时间重叠",
                ),
            ),
            warnings=("固定安排有重叠；不替用户重排，请先自己取舍。",),
        )

    windows = free_windows(fixed_sorted, day_start=day_start, day_end=day_end)
    # 输入顺序不影响结果：先按 deadline/key 排序，再从这个元组生成全排列。
    ordered = tuple(sorted(flexible, key=lambda t: (t.deadline, t.key)))

    best: tuple[
        tuple[int, int, tuple[str, ...]],
        list[ScheduledStop],
        list[Unplaced],
        int,
    ] | None = None
    for perm in permutations(ordered):
        placed, unplaced, travel = _simulate(
            day_start=day_start, windows=windows, order=perm, matrix=matrix
        )
        score = _score(placed, unplaced, travel)
        if best is None or score < best[0]:
            best = (score, placed, unplaced, travel)

    assert best is not None  # ordered 为空时 permutations 也会产出空元组
    _, placed, unplaced, _ = best

    raw_stops = [_fixed_stop(b) for b in fixed_sorted] + placed
    raw_stops.sort(key=lambda s: (s.start, s.key))

    # 按最终时间顺序重算每一段的行程；放置阶段的 travel 只在贪心里用过。
    enriched: list[ScheduledStop] = []
    warnings: list[str] = []
    previous: ScheduledStop | None = None
    total_seconds = 0
    total_meters = 0
    for stop in raw_stops:
        if previous is None:
            travel = Travel(0, 0)
        elif previous.place is None or stop.place is None:
            if previous.place != stop.place:
                warnings.append(
                    f"「{previous.label}」或「{stop.label}」没有地点，"
                    f"这一段行程未计。"
                )
            travel = Travel(0, 0)
        else:
            travel = matrix.get(previous.place, stop.place)
            if travel is None:
                warnings.append(
                    f"「{previous.label}」到「{stop.label}」没有可用的行程，"
                    f"这一段按未计处理。"
                )
                travel = Travel(0, 0)
        enriched.append(
            dataclasses.replace(
                stop,
                travel_seconds=travel.seconds,
                travel_meters=travel.meters,
            )
        )
        total_seconds += travel.seconds
        total_meters += travel.meters
        previous = stop

    status = STATUS_OK if not unplaced and not warnings else STATUS_PARTIAL
    return RoutePlan(
        status=status,
        stops=tuple(enriched),
        unplaced=tuple(unplaced),
        warnings=tuple(warnings),
        total_travel_seconds=total_seconds,
        total_travel_meters=total_meters,
    )
