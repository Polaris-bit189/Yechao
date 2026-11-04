"""课表导入用例 —— 解析、去重、决定写不写。

## 为什么写盘放在最后

用户点「导入」时，最坏的结果不是「导入失败」，而是「导入了一半」。
所以顺序是：**全部解析成功 → 去重 → 一次性原子写**。解析器抛出任何错误，
`set_courses` 都不会被调用。

## `apply=False`

网页先调一次 `apply=False` 看「识别到几节、有没有 warning」，
用户确认覆盖之后才调 `apply=True`。CLI 默认直接写，`--dry-run` 就是
`apply=False`。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CourseImportDeps:
    config: Any  # ConfigStore
    parser: Any  # CourseParser
    tz_offset: int = 8 * 3600


@dataclass(frozen=True)
class CourseImportResult:
    applied: bool
    format: str
    courses: list[Any]
    warnings: list[str]
    duplicates_removed: int


def import_courses(
    deps: CourseImportDeps,
    *,
    fmt: str = "auto",
    content: str = "",
    content_base64: str = "",
    filename: str = "",
    apply: bool = False,
) -> CourseImportResult:
    parsed = deps.parser.parse(
        fmt=fmt,
        content=content,
        content_base64=content_base64,
        filename=filename,
        tz_offset=deps.tz_offset,
    )
    courses = list(parsed["courses"])
    warnings = list(parsed.get("warnings") or [])
    courses, removed = _dedupe(courses)

    if apply:
        deps.config.set_courses(courses)

    return CourseImportResult(
        applied=apply,
        format=str(parsed.get("format") or fmt),
        courses=courses,
        warnings=warnings,
        duplicates_removed=removed,
    )


def _dedupe(courses: list[Any]) -> tuple[list[Any], int]:
    """按 `(label, start, end, place)` 去重，保留第一次出现。

    ※ 重复不是错误（同一节课可能被两行/两个事件表达），但要**计数报出来**，
    不能静默消掉。
    """
    seen: set[tuple[Any, ...]] = set()
    out: list[Any] = []
    removed = 0
    for c in courses:
        key = (c.label, c.start, c.end, c.place)
        if key in seen:
            removed += 1
            continue
        seen.add(key)
        out.append(c)
    out.sort(key=lambda c: (c.start, c.end, c.label))
    return out, removed
