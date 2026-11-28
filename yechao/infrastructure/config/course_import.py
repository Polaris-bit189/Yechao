"""课表导入的格式门面 —— 按扩展名/内容选解析器。

入口层只把「文件名 + 正文或 base64」交给它；它负责：

  · 格式识别（显式 `fmt` 优先，其次扩展名，最后内容嗅探）
  · 大小上限
  · 调对应的解析器

※ 它**不写盘**。写盘在 `application/courses.py` 的用例里，解析全部成功
之后才发生。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from yechao.domain.errors import ConfigError

from yechao.infrastructure.config.course_csv import parse_csv
from yechao.infrastructure.config.course_ics import parse_ics
from yechao.infrastructure.config.course_xlsx import parse_xlsx

_MAX_TEXT_BYTES = 512 * 1024
_VALID_FORMATS = frozenset({"ics", "csv", "xlsx"})


class CourseFileParser:
    """实现 `application.ports.CourseParser`。"""

    def parse(
        self,
        *,
        fmt: str = "auto",
        content: str = "",
        content_base64: str = "",
        filename: str = "",
        tz_offset: int = 8 * 3600,
    ) -> dict[str, Any]:
        chosen = _detect(
            fmt=fmt,
            content=content,
            content_base64=content_base64,
            filename=filename,
        )
        if chosen == "xlsx":
            courses, warnings = parse_xlsx(content_base64, tz_offset=tz_offset)
        else:
            if len((content or "").encode("utf-8")) > _MAX_TEXT_BYTES:
                raise ConfigError(
                    f"课表文本超过 {_MAX_TEXT_BYTES // 1024} KiB 上限"
                )
            if chosen == "ics":
                courses, warnings = parse_ics(content, tz_offset=tz_offset)
            elif chosen == "csv":
                courses, warnings = parse_csv(content, tz_offset=tz_offset)
            else:  # pragma: no cover - _detect 已经收窄
                raise ConfigError(f"不认识的课表格式：{chosen!r}")

        return {"format": chosen, "courses": courses, "warnings": warnings}


def _detect(*, fmt: str, content: str, content_base64: str, filename: str) -> str:
    explicit = (fmt or "auto").strip().lower()
    if explicit != "auto":
        if explicit not in _VALID_FORMATS:
            raise ConfigError(
                f"不认识的课表格式：{fmt!r}；只支持 ics / csv / xlsx / auto"
            )
        return explicit

    suffix = Path(filename or "").suffix.lower()
    if suffix == ".ics":
        return "ics"
    if suffix == ".csv":
        return "csv"
    if suffix == ".xlsx":
        return "xlsx"
    if suffix == ".xls":
        raise ConfigError(
            "旧版 .xls 不支持；请在 Excel/WPS 里另存为 .xlsx 再导入"
        )

    if content_base64.strip():
        return "xlsx"
    head = (content or "").lstrip("﻿").strip().upper()
    if head.startswith("BEGIN:VCALENDAR"):
        return "ics"
    if head:
        return "csv"
    raise ConfigError("没有收到课表内容")
