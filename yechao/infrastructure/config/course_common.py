"""课表解析的公共部分 —— 日期/时刻/每周重复。

※ 放在 infrastructure，不放在 domain：这里会碰 `datetime` 的时区换算与
文件格式细节。domain 只拿到已经算好的 `Course`（Unix 秒）。

## 时间口径

全项目只有一个本地日口径（`domain/days.py`，默认 UTC+8）。这里的
`tz_offset` 由调用方传进来，不在模块里取当前时区，也不用 `datetime.now()`。

## 一周重复

CSV / XLSX 的 `repeat_until` 与 ICS 的 `RRULE:FREQ=WEEKLY` 都在导入时
**展开成具体时段**。原因：`Course` 只有绝对开始/结束，没有「规则」字段；
导入时展开之后，查询「某天有哪些课」就是一次简单比较。
"""

from __future__ import annotations

import datetime as _dt
import re

from yechao.domain.conflicts import Course
from yechao.domain.errors import ConfigError

#: 一份课表最多多少节（展开之后）。超过就报错，不静默截断。
MAX_COURSES = 2000

#: 单个 ICS 事件最多展开多少次。
MAX_EVENT_OCCURRENCES = 500

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$")


def parse_date(value: str, *, field: str = "date") -> tuple[int, int, int]:
    """`YYYY-MM-DD` → `(年, 月, 日)`。不合法抛 `ConfigError`。"""
    text = (value or "").strip().replace("/", "-")
    parts = text.split("-")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        text = f"{int(parts[0]):04d}-{int(parts[1]):02d}-{int(parts[2]):02d}"
    if not _DATE_RE.match(text):
        raise ConfigError(f"{field} 必须是 YYYY-MM-DD（现在写的是 {value!r}）")
    try:
        d = _dt.date.fromisoformat(text)
    except ValueError:
        raise ConfigError(f"{field} 不是一个真实日期：{value!r}") from None
    return d.year, d.month, d.day


def parse_time(value: str, *, field: str = "start") -> tuple[int, int, int]:
    """`HH:MM` / `HH:MM:SS` → `(时, 分, 秒)`。"""
    text = (value or "").strip()
    m = _TIME_RE.match(text)
    if not m:
        raise ConfigError(f"{field} 必须是 HH:MM 或 HH:MM:SS（现在写的是 {value!r}）")
    hh, mm, ss = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
    if not (0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59):
        raise ConfigError(f"{field} 的时分秒越界：{value!r}")
    return hh, mm, ss


def local_ts(date_str: str, time_str: str, tz_offset: int, *, field: str = "") -> int:
    """`日期 + 时刻` → Unix 秒（项目本地时区）。"""
    y, m, d = parse_date(date_str, field=field or "date")
    hh, mm, ss = parse_time(time_str, field=field or "start")
    # 用 UTC 钟读、再减去本地偏移 —— 与 `domain/days.py::Clock` 同一口径，
    # 不依赖跑程序的机器时区。
    return int(
        _dt.datetime(y, m, d, hh, mm, ss, tzinfo=_dt.timezone.utc).timestamp()
    ) - tz_offset


def day_end_ts(date_str: str, tz_offset: int) -> int:
    """某个本地日的最后一秒（用于 `repeat_until` 的闭区间）。"""
    y, m, d = parse_date(date_str, field="repeat_until")
    return int(
        _dt.datetime(y, m, d, 23, 59, 59, tzinfo=_dt.timezone.utc).timestamp()
    ) - tz_offset


def expand_weekly_rows(
    *,
    label: str,
    date_str: str,
    start_str: str,
    end_str: str,
    place: str,
    repeat_until: str,
    tz_offset: int,
    row_label: str = "",
) -> list[Course]:
    """一行表格 → 一到多节课（按周重复展开）。

    `repeat_until` 为空 = 只上一次；有值 = 从 `date` 起，每周同一天，
    直到 `repeat_until`（含当天）。
    """
    name = (label or "").strip()
    if not name:
        raise ConfigError(f"{row_label or '课表'}：课程名称不能为空")

    start_ts = local_ts(date_str, start_str, tz_offset, field="开始时间")
    end_ts = local_ts(date_str, end_str, tz_offset, field="结束时间")
    if end_ts <= start_ts:
        # 跨午夜：结束时刻落在下一天。放行，并按第二天算。
        end_ts += 24 * 3600

    place_text = (place or "").strip() or None
    out = [Course(label=name, start=start_ts, end=end_ts, place=place_text)]

    until = (repeat_until or "").strip()
    if until:
        until_ts = day_end_ts(until, tz_offset)
        if until_ts < start_ts:
            raise ConfigError(
                f"{row_label or '课表'}：repeat_until（{until}）早于首次日期"
            )
        cur_start, cur_end = start_ts, end_ts
        while cur_start + 7 * 86400 <= until_ts:
            cur_start += 7 * 86400
            cur_end += 7 * 86400
            out.append(Course(label=name, start=cur_start, end=cur_end, place=place_text))
            if len(out) > MAX_EVENT_OCCURRENCES:
                raise ConfigError(
                    f"{row_label or '课表'}：重复次数超过 {MAX_EVENT_OCCURRENCES}，"
                    f"请缩短 repeat_until"
                )
    return out


def check_total(courses: list[Course]) -> None:
    """总量上限。超过就报错，不截断。"""
    if len(courses) > MAX_COURSES:
        raise ConfigError(
            f"课表展开后有 {len(courses)} 节，超过上限 {MAX_COURSES}；"
            f"请缩小时间范围"
        )


def clean_text(value: str) -> str:
    """ICS 文本转义：`\\n` / `\\,` / `\\;` / `\\\\`。"""
    return (
        (value or "")
        .replace("\\n", "\n")
        .replace("\\N", "\n")
        .replace("\\,", ",")
        .replace("\\;", ";")
        .replace("\\\\", "\\")
        .strip()
    )
