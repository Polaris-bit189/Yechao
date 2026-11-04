"""课表解析 —— ICS / CSV / XLSX 的接受与拒绝。

※ 样本全部自己造：日期、课程名、教室都是编的，格式对就够。
※ 不联网、不读仓库外的文件。
"""

from __future__ import annotations

import base64
import datetime as _dt
import io
import zipfile

import pytest

from yechao.domain.errors import ConfigError
from yechao.infrastructure.config.course_common import local_ts
from yechao.infrastructure.config.course_csv import parse_csv
from yechao.infrastructure.config.course_ics import parse_ics
from yechao.infrastructure.config.course_xlsx import parse_xlsx

TZ = 8 * 3600


def _ts(date: str, time: str) -> int:
    return local_ts(date, time, TZ)


# ── ICS ─────────────────────────────────────────────────────────────


def test_ics_单个事件() -> None:
    text = "\r\n".join([
        "BEGIN:VCALENDAR",
        "BEGIN:VEVENT",
        "SUMMARY:高等数学",
        "LOCATION:教三-201",
        "DTSTART:20261104T080000",
        "DTEND:20261104T090000",
        "END:VEVENT",
        "END:VCALENDAR",
    ])
    courses, warnings = parse_ics(text, tz_offset=TZ)
    assert warnings == []
    assert len(courses) == 1
    c = courses[0]
    assert c.label == "高等数学"
    assert c.place == "教三-201"
    assert c.start == _ts("2026-11-04", "08:00:00")
    assert c.end == _ts("2026-11-04", "09:00:00")


def test_ics_折行() -> None:
    text = "\r\n".join([
        "BEGIN:VCALENDAR",
        "BEGIN:VEVENT",
        "SUMMARY:高等",
        " 数学",
        "DTSTART:20261104T080000",
        "DURATION:PT90M",
        "END:VEVENT",
        "END:VCALENDAR",
    ])
    courses, _ = parse_ics(text, tz_offset=TZ)
    assert courses[0].label == "高等数学"
    assert courses[0].end - courses[0].start == 90 * 60


def test_ics_utc_时间() -> None:
    text = "\r\n".join([
        "BEGIN:VCALENDAR",
        "BEGIN:VEVENT",
        "SUMMARY:UTC 课",
        "DTSTART:20261104T000000Z",
        "DTEND:20261104T010000Z",
        "END:VEVENT",
        "END:VCALENDAR",
    ])
    courses, _ = parse_ics(text, tz_offset=TZ)
    assert courses[0].start == 1793750400  # 2026-11-04T00:00:00Z


def test_ics_上海时区() -> None:
    text = "\r\n".join([
        "BEGIN:VCALENDAR",
        "BEGIN:VEVENT",
        "SUMMARY:上海课",
        "DTSTART;TZID=Asia/Shanghai:20261104T080000",
        "DTEND;TZID=Asia/Shanghai:20261104T090000",
        "END:VEVENT",
        "END:VCALENDAR",
    ])
    courses, _ = parse_ics(text, tz_offset=TZ)
    assert courses[0].start == _ts("2026-11-04", "08:00:00")


def test_ics_每周重复_按星期与次数() -> None:
    text = "\r\n".join([
        "BEGIN:VCALENDAR",
        "BEGIN:VEVENT",
        "SUMMARY:每周课",
        "DTSTART:20261102T080000",  # 周一
        "DTEND:20261102T090000",
        "RRULE:FREQ=WEEKLY;BYDAY=MO,WE;COUNT=4",
        "END:VEVENT",
        "END:VCALENDAR",
    ])
    courses, _ = parse_ics(text, tz_offset=TZ)
    assert [c.start for c in courses] == [
        _ts("2026-11-02", "08:00:00"),
        _ts("2026-11-04", "08:00:00"),
        _ts("2026-11-09", "08:00:00"),
        _ts("2026-11-11", "08:00:00"),
    ]


def test_ics_每周重复_until() -> None:
    text = "\r\n".join([
        "BEGIN:VCALENDAR",
        "BEGIN:VEVENT",
        "SUMMARY:每周课",
        "DTSTART:20261102T080000",
        "DTEND:20261102T090000",
        "RRULE:FREQ=WEEKLY;UNTIL=20261116T235959Z",
        "END:VEVENT",
        "END:VCALENDAR",
    ])
    courses, _ = parse_ics(text, tz_offset=TZ)
    assert len(courses) == 3  # 11/2, 11/9, 11/16


def test_ics_全天事件跳过() -> None:
    text = "\r\n".join([
        "BEGIN:VCALENDAR",
        "BEGIN:VEVENT",
        "SUMMARY:全天",
        "DTSTART;VALUE=DATE:20261104",
        "END:VEVENT",
        "END:VCALENDAR",
    ])
    with pytest.raises(ConfigError):
        parse_ics(text, tz_offset=TZ)


def test_ics_无限重复拒绝() -> None:
    text = "\r\n".join([
        "BEGIN:VCALENDAR",
        "BEGIN:VEVENT",
        "SUMMARY:无限",
        "DTSTART:20261102T080000",
        "DTEND:20261102T090000",
        "RRULE:FREQ=WEEKLY",
        "END:VEVENT",
        "END:VCALENDAR",
    ])
    with pytest.raises(ConfigError, match="COUNT/UNTIL"):
        parse_ics(text, tz_offset=TZ)


def test_ics_不认识的时区拒绝() -> None:
    text = "\r\n".join([
        "BEGIN:VCALENDAR",
        "BEGIN:VEVENT",
        "SUMMARY:纽约课",
        "DTSTART;TZID=America/New_York:20261104T080000",
        "DTEND;TZID=America/New_York:20261104T090000",
        "END:VEVENT",
        "END:VCALENDAR",
    ])
    with pytest.raises(ConfigError, match="时区"):
        parse_ics(text, tz_offset=TZ)


def test_ics_exdate_拒绝() -> None:
    text = "\r\n".join([
        "BEGIN:VCALENDAR",
        "BEGIN:VEVENT",
        "SUMMARY:排除",
        "DTSTART:20261102T080000",
        "DTEND:20261102T090000",
        "EXDATE:20261109T080000",
        "END:VEVENT",
        "END:VCALENDAR",
    ])
    with pytest.raises(ConfigError, match="EXDATE"):
        parse_ics(text, tz_offset=TZ)


# ── CSV ─────────────────────────────────────────────────────────────


def test_csv_基本行() -> None:
    text = "label,date,start,end,place\n高等数学,2026-11-04,08:00,09:30,教三-201\n"
    courses, _ = parse_csv(text, tz_offset=TZ)
    assert len(courses) == 1
    assert courses[0].label == "高等数学"
    assert courses[0].place == "教三-201"
    assert courses[0].start == _ts("2026-11-04", "08:00:00")


def test_csv_中文表头与_bom() -> None:
    text = "﻿课程,日期,开始时间,结束时间,地点\n大学物理,2026/11/5,9:00,10:00,实验楼\n"
    courses, _ = parse_csv(text, tz_offset=TZ)
    assert courses[0].label == "大学物理"
    assert courses[0].place == "实验楼"


def test_csv_引号里的逗号() -> None:
    text = 'label,date,start,end,place\n"讲座, 第一讲",2026-11-04,08:00,09:00,"教三, 201"\n'
    courses, _ = parse_csv(text, tz_offset=TZ)
    assert courses[0].label == "讲座, 第一讲"
    assert courses[0].place == "教三, 201"


def test_csv_每周重复() -> None:
    text = (
        "label,date,start,end,place,repeat_until\n"
        "体育,2026-11-02,08:00,09:00,操场,2026-11-16\n"
    )
    courses, _ = parse_csv(text, tz_offset=TZ)
    assert [c.start for c in courses] == [
        _ts("2026-11-02", "08:00:00"),
        _ts("2026-11-09", "08:00:00"),
        _ts("2026-11-16", "08:00:00"),
    ]


def test_csv_跨午夜按第二天算() -> None:
    text = "label,date,start,end\n晚课,2026-11-04,23:00,01:00\n"
    courses, _ = parse_csv(text, tz_offset=TZ)
    assert courses[0].end - courses[0].start == 2 * 3600


def test_csv_坏行报行号() -> None:
    text = "label,date,start,end\n高数,2026-13-40,08:00,09:00\n"
    with pytest.raises(ConfigError, match="第 2 行"):
        parse_csv(text, tz_offset=TZ)


def test_csv_缺表头拒绝() -> None:
    with pytest.raises(ConfigError, match="表头缺少"):
        parse_csv("label,date\n高数,2026-11-04\n", tz_offset=TZ)


# ── XLSX ────────────────────────────────────────────────────────────


def _xlsx(sheet_xml: str, shared_xml: str | None = None, extra: dict[str, str] | None = None) -> str:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
        if shared_xml is not None:
            zf.writestr("xl/sharedStrings.xml", shared_xml)
        for name, body in (extra or {}).items():
            zf.writestr(name, body)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _sheet(rows: str) -> str:
    return (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{rows}</sheetData></worksheet>"
    )


def _inline_cell(ref: str, text: str) -> str:
    return f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>'


def _num_cell(ref: str, value: str) -> str:
    return f'<c r="{ref}"><v>{value}</v></c>'


def test_xlsx_共享字符串与数字日期时间() -> None:
    date_serial = (_dt.date(2026, 11, 4) - _dt.date(1899, 12, 30)).days
    rows = (
        "<row r=\"1\">"
        + _inline_cell("A1", "label")
        + _inline_cell("B1", "date")
        + _inline_cell("C1", "start")
        + _inline_cell("D1", "end")
        + _inline_cell("E1", "place")
        + "</row>"
        "<row r=\"2\">"
        + '<c r="A2" t="s"><v>0</v></c>'
        + _num_cell("B2", str(date_serial))
        + _num_cell("C2", str(8 / 24))
        + _num_cell("D2", str(9.5 / 24))
        + '<c r="E2" t="s"><v>1</v></c>'
        + "</row>"
    )
    shared = (
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<si><t>高等数学</t></si><si><t>教三-201</t></si></sst>"
    )
    courses, warnings = parse_xlsx(_xlsx(_sheet(rows), shared), tz_offset=TZ)
    assert warnings == []
    assert courses[0].label == "高等数学"
    assert courses[0].place == "教三-201"
    assert courses[0].start == _ts("2026-11-04", "08:00:00")
    assert courses[0].end == _ts("2026-11-04", "09:30:00")


def test_xlsx_多工作表_warning() -> None:
    rows = (
        "<row r=\"1\">"
        + _inline_cell("A1", "label")
        + _inline_cell("B1", "date")
        + _inline_cell("C1", "start")
        + _inline_cell("D1", "end")
        + "</row>"
        "<row r=\"2\">"
        + _inline_cell("A2", "课")
        + _inline_cell("B2", "2026-11-04")
        + _inline_cell("C2", "08:00")
        + _inline_cell("D2", "09:00")
        + "</row>"
    )
    payload = _xlsx(
        _sheet(rows),
        extra={"xl/worksheets/sheet2.xml": _sheet("")},
    )
    _, warnings = parse_xlsx(payload, tz_offset=TZ)
    assert "只读取了第一个工作表" in warnings


def test_xlsx_旧版_xls_拒绝() -> None:
    payload = base64.b64encode(b"\xd0\xcf\x11\xe0" + b"\x00" * 20).decode("ascii")
    with pytest.raises(ConfigError, match="xls"):
        parse_xlsx(payload, tz_offset=TZ)


def test_xlsx_坏压缩包拒绝() -> None:
    payload = base64.b64encode(b"not a zip").decode("ascii")
    with pytest.raises(ConfigError, match="xlsx"):
        parse_xlsx(payload, tz_offset=TZ)


def test_xlsx_共享字符串越界拒绝() -> None:
    rows = (
        "<row r=\"1\">"
        + _inline_cell("A1", "label")
        + _inline_cell("B1", "date")
        + _inline_cell("C1", "start")
        + _inline_cell("D1", "end")
        + "</row>"
        "<row r=\"2\">"
        + '<c r="A2" t="s"><v>9</v></c>'
        + _inline_cell("B2", "2026-11-04")
        + _inline_cell("C2", "08:00")
        + _inline_cell("D2", "09:00")
        + "</row>"
    )
    shared = '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>课</t></si></sst>'
    with pytest.raises(ConfigError, match="共享字符串"):
        parse_xlsx(_xlsx(_sheet(rows), shared), tz_offset=TZ)


def test_xlsx_公式没有缓存值拒绝() -> None:
    rows = (
        "<row r=\"1\">"
        + _inline_cell("A1", "label")
        + _inline_cell("B1", "date")
        + _inline_cell("C1", "start")
        + _inline_cell("D1", "end")
        + "</row>"
        "<row r=\"2\">"
        + '<c r="A2"><f>CONCAT("课")</f></c>'
        + _inline_cell("B2", "2026-11-04")
        + _inline_cell("C2", "08:00")
        + _inline_cell("D2", "09:00")
        + "</row>"
    )
    with pytest.raises(ConfigError, match="公式"):
        parse_xlsx(_xlsx(_sheet(rows)), tz_offset=TZ)
