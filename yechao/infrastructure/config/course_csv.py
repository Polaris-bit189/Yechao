"""`.csv` 课表解析 —— 一张表头 + 每周重复。

表头（英文或常见中文别名）：

    label,date,start,end,place,repeat_until

* `label` 必填：课程名
* `date` 必填：首次日期 `YYYY-MM-DD`
* `start` / `end` 必填：`HH:MM` 或 `HH:MM:SS`
* `place` 选填
* `repeat_until` 选填：`YYYY-MM-DD`，含当天，每周同一天重复

坏行**报行号**并停止；不跳过、不猜。
"""

from __future__ import annotations

import csv
import io

from yechao.domain.conflicts import Course
from yechao.domain.errors import ConfigError

from yechao.infrastructure.config.course_common import (
    check_total,
    expand_weekly_rows,
)

_HEADER_ALIASES = {
    "label": {"label", "name", "title", "课程", "课程名", "课程名称", "名称", "标题"},
    "date": {"date", "日期", "首次日期", "上课日期"},
    "start": {"start", "开始", "开始时间", "上课时间"},
    "end": {"end", "结束", "结束时间", "下课时间"},
    "place": {"place", "location", "地点", "教室", "位置"},
    "repeat_until": {"repeat_until", "repeat", "重复到", "截止日期", "结束日期"},
}

_REQUIRED = ("label", "date", "start", "end")


def parse_csv(text: str, *, tz_offset: int) -> tuple[list[Course], list[str]]:
    body = (text or "").lstrip("﻿")
    if not body.strip():
        raise ConfigError("课表文件是空的")

    reader = csv.reader(io.StringIO(body))
    rows = list(reader)
    if not rows:
        raise ConfigError("课表文件是空的")

    header = _header_map(rows[0])
    missing = [name for name in _REQUIRED if name not in header]
    if missing:
        raise ConfigError(
            "CSV 表头缺少：" + "、".join(missing) +
            "。需要的列是 label,date,start,end（place,repeat_until 可选）"
        )

    courses: list[Course] = []
    warnings: list[str] = []
    for line_no, row in enumerate(rows[1:], start=2):
        if not row or all(not (c or "").strip() for c in row):
            continue
        values = {
            field: (row[idx].strip() if idx < len(row) else "")
            for field, idx in header.items()
        }
        try:
            courses.extend(
                expand_weekly_rows(
                    label=values.get("label", ""),
                    date_str=values.get("date", ""),
                    start_str=values.get("start", ""),
                    end_str=values.get("end", ""),
                    place=values.get("place", ""),
                    repeat_until=values.get("repeat_until", ""),
                    tz_offset=tz_offset,
                    row_label=f"CSV 第 {line_no} 行",
                )
            )
        except ConfigError as e:
            raise ConfigError(f"CSV 第 {line_no} 行：{e}") from None

    if not courses:
        raise ConfigError("CSV 里没有识别到任何课程")
    check_total(courses)
    return courses, warnings


def _header_map(row: list[str]) -> dict[str, int]:
    """表头 → 字段下标。重复字段以第一次出现为准。"""
    out: dict[str, int] = {}
    for idx, raw in enumerate(row):
        key = (raw or "").strip().lower()
        for field, aliases in _HEADER_ALIASES.items():
            if key in aliases and field not in out:
                out[field] = idx
                break
    return out
