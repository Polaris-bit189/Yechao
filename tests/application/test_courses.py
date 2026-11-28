"""课表导入用例 —— 全部解析成功才写盘。

※ 用假 parser / 假 config，不碰文件、不碰网络。
"""

from __future__ import annotations

import pytest

from yechao.application.courses import CourseImportDeps, import_courses
from yechao.domain.conflicts import Course
from yechao.domain.errors import ConfigError


class _Parser:
    def __init__(self, courses: list[Course], *, warnings=None) -> None:
        self.courses = courses
        self.warnings = warnings or []
        self.calls: list[dict] = []

    def parse(self, **kw):
        self.calls.append(kw)
        return {"format": "csv", "courses": list(self.courses), "warnings": list(self.warnings)}


class _BrokenParser:
    def parse(self, **kw):
        raise ConfigError("解析失败")


class _Config:
    def __init__(self) -> None:
        self.written: list[list[Course]] | None = None

    def set_courses(self, courses: list[Course]) -> None:
        self.written = list(courses)


def _c(label: str, start: int, place: str | None = None) -> Course:
    return Course(label=label, start=start, end=start + 3600, place=place)


def test_apply_false_不写盘() -> None:
    cfg = _Config()
    parser = _Parser([_c("高数", 1000)])
    result = import_courses(
        CourseImportDeps(config=cfg, parser=parser), content="x", apply=False
    )
    assert result.applied is False
    assert cfg.written is None
    assert len(result.courses) == 1


def test_apply_true_整份替换() -> None:
    cfg = _Config()
    parser = _Parser([_c("高数", 1000)])
    result = import_courses(
        CourseImportDeps(config=cfg, parser=parser), content="x", apply=True
    )
    assert result.applied is True
    assert cfg.written == [_c("高数", 1000)]


def test_解析失败一个字节都不写() -> None:
    cfg = _Config()
    with pytest.raises(ConfigError):
        import_courses(
            CourseImportDeps(config=cfg, parser=_BrokenParser()), content="x", apply=True
        )
    assert cfg.written is None


def test_去重并计数() -> None:
    cfg = _Config()
    parser = _Parser([_c("高数", 1000), _c("高数", 1000), _c("大物", 2000)])
    result = import_courses(
        CourseImportDeps(config=cfg, parser=parser), content="x", apply=False
    )
    assert len(result.courses) == 2
    assert result.duplicates_removed == 1


def test_时间窗口传给解析器() -> None:
    parser = _Parser([_c("高数", 1000)])
    import_courses(
        CourseImportDeps(config=_Config(), parser=parser, tz_offset=8 * 3600),
        content="x",
    )
    assert parser.calls[0]["tz_offset"] == 8 * 3600
