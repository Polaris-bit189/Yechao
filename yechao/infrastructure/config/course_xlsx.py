"""`.xlsx` 课表解析 —— 只用标准库，不引入 openpyxl。

## 为什么手写

三步复现要求 clone 后 `pip install -e .` 不为课表导入额外装包。导入是
一次性小文件，支持课程表需要的子集就够了：

  · 第一张工作表（多表时 warning）
  · 共享字符串 / 内联字符串 / 普通文本 / 数字
  · 数字日期（Excel 1900 日期系统）与数字时刻（一天的小数）
  · 表头：label,date,start,end,place,repeat_until（支持常见中文别名）

## 不支持就报错

  · 旧版 `.xls`（OLE 容器）—— 提示另存为 `.xlsx`
  · 公式但没有缓存值、布尔单元格、错误单元格
  · 超过体积/条目上限的压缩包

不静默跳过：一份看起来「导入成功」但少了一半课程的课表，比导入失败更坏。
"""

from __future__ import annotations

import base64
import binascii
import datetime as _dt
import io
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass

from yechao.domain.conflicts import Course
from yechao.domain.errors import ConfigError

from yechao.infrastructure.config.course_common import (
    check_total,
    expand_weekly_rows,
)

_MAX_ZIP_ENTRIES = 200
_MAX_UNCOMPRESSED = 8 * 1024 * 1024
_MAX_COMPRESSED = 3 * 1024 * 1024
_MAX_ROWS = 5000

_HEADER_ALIASES = {
    "label": {"label", "name", "title", "课程", "课程名", "课程名称", "名称", "标题"},
    "date": {"date", "日期", "首次日期", "上课日期"},
    "start": {"start", "开始", "开始时间", "上课时间"},
    "end": {"end", "结束", "结束时间", "下课时间"},
    "place": {"place", "location", "地点", "教室", "位置"},
    "repeat_until": {"repeat_until", "repeat", "重复到", "截止日期", "结束日期"},
}
_REQUIRED = ("label", "date", "start", "end")

_EXCEL_EPOCH = _dt.date(1899, 12, 30)
_OLE_MAGIC = b"\xd0\xcf\x11\xe0"


@dataclass(frozen=True)
class _Cell:
    text: str
    numeric: bool


def parse_xlsx(
    content_base64: str, *, tz_offset: int
) -> tuple[list[Course], list[str]]:
    data = _decode_base64(content_base64)
    if data.startswith(_OLE_MAGIC):
        raise ConfigError(
            "这是旧版 .xls 文件，不支持；请在 Excel/WPS 里另存为 .xlsx 再导入"
        )
    if len(data) > _MAX_COMPRESSED:
        raise ConfigError(f"xlsx 文件超过 {_MAX_COMPRESSED // 1024 // 1024} MiB 上限")

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            infos = zf.infolist()
            if len(infos) > _MAX_ZIP_ENTRIES:
                raise ConfigError("xlsx 压缩包里的条目过多")
            if sum(i.file_size for i in infos) > _MAX_UNCOMPRESSED:
                raise ConfigError(
                    f"xlsx 解压后超过 {_MAX_UNCOMPRESSED // 1024 // 1024} MiB 上限"
                )
            names = set(zf.namelist())
            sheets = sorted(
                n for n in names
                if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
            )
            if not sheets:
                raise ConfigError("xlsx 里没有工作表")
            sheet = (
                "xl/worksheets/sheet1.xml"
                if "xl/worksheets/sheet1.xml" in sheets
                else sheets[0]
            )
            warnings = ["只读取了第一个工作表"] if len(sheets) > 1 else []
            shared = _shared_strings(zf, names)
            rows = _sheet_rows(zf.read(sheet), shared)
    except zipfile.BadZipFile:
        raise ConfigError("这不是一个有效的 .xlsx 文件（压缩包损坏）") from None

    if not rows:
        raise ConfigError("工作表是空的")

    header = _header_map(rows[0])
    missing = [name for name in _REQUIRED if name not in header]
    if missing:
        raise ConfigError(
            "xlsx 表头缺少：" + "、".join(missing) +
            "。需要的列是 label,date,start,end（place,repeat_until 可选）"
        )

    courses: list[Course] = []
    for row_no, row in enumerate(rows[1:], start=2):
        if row_no > _MAX_ROWS:
            raise ConfigError(f"表格超过 {_MAX_ROWS} 行上限")
        if not row or all(not c.text.strip() for c in row):
            continue
        values: dict[str, str] = {}
        for field, idx in header.items():
            cell = row[idx] if idx < len(row) else _Cell("", False)
            values[field] = _field_text(field, cell, row_no)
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
                    row_label=f"xlsx 第 {row_no} 行",
                )
            )
        except ConfigError as e:
            raise ConfigError(f"xlsx 第 {row_no} 行：{e}") from None

    if not courses:
        raise ConfigError("xlsx 里没有识别到任何课程")
    check_total(courses)
    return courses, warnings


# ── 文件与 XML ──────────────────────────────────────────────────────


def _decode_base64(value: str) -> bytes:
    text = (value or "").strip()
    if not text:
        raise ConfigError("没有收到 xlsx 内容")
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        raise ConfigError("xlsx 内容不是合法的 base64") from None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _children(elem: ET.Element, name: str) -> list[ET.Element]:
    return [c for c in list(elem) if _local(c.tag) == name]


def _text(elem: ET.Element) -> str:
    return "".join(t.text or "" for t in elem.iter() if _local(t.tag) == "t")


def _shared_strings(zf: zipfile.ZipFile, names: set[str]) -> list[str]:
    if "xl/sharedStrings.xml" not in names:
        return []
    root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    return [_text(si) for si in root.iter() if _local(si.tag) == "si"]


def _sheet_rows(xml: bytes, shared: list[str]) -> list[list[_Cell]]:
    root = ET.fromstring(xml)
    data = next((c for c in root.iter() if _local(c.tag) == "sheetData"), None)
    if data is None:
        return []
    rows: list[list[_Cell]] = []
    for row in (c for c in list(data) if _local(c.tag) == "row"):
        cells: dict[int, _Cell] = {}
        next_col = 0
        for cell in (c for c in list(row) if _local(c.tag) == "c"):
            ref = cell.attrib.get("r", "")
            col = _col_index(ref) if ref else next_col
            next_col = col + 1
            cells[col] = _cell_value(cell, shared)
        if not cells:
            rows.append([])
            continue
        width = max(cells) + 1
        rows.append([cells.get(i, _Cell("", False)) for i in range(width)])
    return rows


def _col_index(ref: str) -> int:
    letters = "".join(ch for ch in ref if ch.isalpha()).upper()
    if not letters:
        return 0
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - ord("A") + 1)
    return n - 1


def _cell_value(cell: ET.Element, shared: list[str]) -> _Cell:
    kind = cell.attrib.get("t", "")
    v = next((c for c in list(cell) if _local(c.tag) == "v"), None)
    formula = next((c for c in list(cell) if _local(c.tag) == "f"), None)
    if formula is not None and v is None:
        raise ConfigError("xlsx 里有公式但没有缓存值；请在 Excel 里另存一份")
    if kind == "inlineStr":
        is_elem = next((c for c in list(cell) if _local(c.tag) == "is"), None)
        return _Cell(_text(is_elem) if is_elem is not None else "", False)
    if v is None:
        return _Cell("", False)
    raw = v.text or ""
    if kind == "s":
        try:
            return _Cell(shared[int(raw)], False)
        except (ValueError, IndexError):
            raise ConfigError("xlsx 的共享字符串下标越界") from None
    if kind == "b":
        raise ConfigError("xlsx 里有布尔单元格，课表单元格必须是文本或数字")
    if kind == "e":
        raise ConfigError("xlsx 里有错误单元格，请先在 Excel 里修好")
    if kind in ("str", ""):
        # 数字单元格用 t 缺省；文本公式结果用 t="str"。
        numeric = kind == ""
        return _Cell(raw, numeric)
    raise ConfigError(f"xlsx 单元格类型不认识：{kind!r}")


# ── 表头与字段 ──────────────────────────────────────────────────────


def _header_map(row: list[_Cell]) -> dict[str, int]:
    out: dict[str, int] = {}
    for idx, cell in enumerate(row):
        key = cell.text.strip().lower()
        for field, aliases in _HEADER_ALIASES.items():
            if key in aliases and field not in out:
                out[field] = idx
                break
    return out


def _field_text(field: str, cell: _Cell, row_no: int) -> str:
    text = cell.text.strip()
    if field in ("date", "repeat_until"):
        return _date_text(cell, row_no)
    if field in ("start", "end"):
        return _time_text(cell, row_no)
    return text


def _date_text(cell: _Cell, row_no: int) -> str:
    text = cell.text.strip()
    if not text:
        return ""
    if cell.numeric:
        try:
            serial = float(text)
        except ValueError:
            raise ConfigError(f"xlsx 第 {row_no} 行的日期不是数字") from None
        if serial <= 0:
            raise ConfigError(f"xlsx 第 {row_no} 行的日期序列非法")
        if int(serial) == 60:
            raise ConfigError(
                f"xlsx 第 {row_no} 行是 Excel 的假日期 1900-02-29，请改掉"
            )
        d = _EXCEL_EPOCH + _dt.timedelta(days=int(serial))
        return d.isoformat()
    # 文本日期：接受 YYYY-MM-DD 与 YYYY/M/D。
    normalized = text.replace("/", "-")
    parts = normalized.split("-")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        return f"{int(parts[0]):04d}-{int(parts[1]):02d}-{int(parts[2]):02d}"
    raise ConfigError(
        f"xlsx 第 {row_no} 行的日期要写成 YYYY-MM-DD（现在 {text!r}）"
    )


def _time_text(cell: _Cell, row_no: int) -> str:
    text = cell.text.strip()
    if not text:
        return ""
    if cell.numeric:
        try:
            serial = float(text)
        except ValueError:
            raise ConfigError(f"xlsx 第 {row_no} 行的时间不是数字") from None
        if not (0 <= serial < 1):
            raise ConfigError(
                f"xlsx 第 {row_no} 行的时间必须是一天之内的小数（现在 {serial}）"
            )
        seconds = int(round(serial * 86400))
        if seconds >= 86400:
            raise ConfigError(f"xlsx 第 {row_no} 行的时间四舍五入到了下一天")
        hh, rem = divmod(seconds, 3600)
        mm, ss = divmod(rem, 60)
        return f"{hh:02d}:{mm:02d}:{ss:02d}"
    m = re.match(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$", text)
    if not m:
        raise ConfigError(
            f"xlsx 第 {row_no} 行的时间要写成 HH:MM 或 HH:MM:SS（现在 {text!r}）"
        )
    return text
