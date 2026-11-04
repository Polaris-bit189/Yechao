"""`.ics` 课表解析 —— 只支持课程需要的那个子集。

## 支持

  · `VEVENT`（其他组件忽略）
  · `SUMMARY` / `LOCATION`
  · `DTSTART` / `DTEND` / `DURATION`
  · `RRULE:FREQ=WEEKLY` + `INTERVAL=1` + `BYDAY` + `COUNT` 或 `UNTIL`

## 不支持就报错，不猜

  · 全天事件 —— 不是课程时段，跳过并 warning
  · 非东八区的 `TZID` —— 明确报错，要求先导出为东八区或 UTC
  · `DAILY` / `MONTHLY` / `EXDATE` / `RDATE` / 复杂 `BYSETPOS` —— 明确报错
  · 无限重复（没有 COUNT / UNTIL）—— 明确报错

理由：课表导入是「一次解析，全部成功才落盘」。悄悄猜一个时区或悄悄
跳过一半事件，会让用户以为课表导进去了。
"""

from __future__ import annotations

import datetime as _dt
import re

from yechao.domain.conflicts import Course
from yechao.domain.errors import ConfigError

from yechao.infrastructure.config.course_common import (
    MAX_EVENT_OCCURRENCES,
    check_total,
    clean_text,
    day_end_ts,
    local_ts,
    parse_date,
    parse_time,
)

_DT_RE = re.compile(r"^(\d{8})T(\d{4}|\d{6})(Z?)$")
_DATE_ONLY_RE = re.compile(r"^\d{8}$")
_DURATION_RE = re.compile(
    r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$"
)

#: 只接受这些时区。其它 TZID 直接报错，不依赖 Windows 上可能缺失的 tzdata。
_LOCAL_TZIDS = frozenset({"", "ASIA/SHANGHAI", "PRC", "CST", "CHINA STANDARD TIME"})
_UTC_TZIDS = frozenset({"UTC", "GMT", "Z"})

_WEEKDAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}


def parse_ics(text: str, *, tz_offset: int) -> tuple[list[Course], list[str]]:
    """ICS 正文 → `(课程, warnings)`。"""
    body = (text or "").lstrip("﻿")
    if not body.strip():
        raise ConfigError("课表文件是空的")

    events = _events(_unfold(body))
    courses: list[Course] = []
    warnings: list[str] = []

    for i, event in enumerate(events, start=1):
        uid = _first(event, "UID") or f"第 {i} 个事件"
        status = (_first(event, "STATUS") or "").upper()
        if status == "CANCELLED":
            warnings.append(f"{uid} 已取消，已跳过")
            continue
        if _first(event, "EXDATE") or _first(event, "RDATE"):
            raise ConfigError(
                f"{uid} 用了 EXDATE/RDATE，本版不支持；请导出为具体事件"
            )

        summary = clean_text(_first(event, "SUMMARY") or "")
        if not summary:
            raise ConfigError(f"{uid} 没有 SUMMARY（课程名）")

        dtstart = event.get("DTSTART")
        if not dtstart:
            raise ConfigError(f"{uid} 没有 DTSTART")
        start_ts, date_only = _parse_dt(dtstart[0][0], dtstart[0][1], tz_offset, uid)
        if date_only:
            warnings.append(f"{uid} 是全天事件，不是课程时段，已跳过")
            continue

        dtend = event.get("DTEND")
        duration = _first(event, "DURATION")
        if dtend and duration:
            raise ConfigError(f"{uid} 同时有 DTEND 与 DURATION，不知道该信哪个")
        if dtend:
            end_ts, end_date_only = _parse_dt(
                dtend[0][0], dtend[0][1], tz_offset, uid
            )
            if end_date_only:
                raise ConfigError(f"{uid} 的 DTEND 是日期而不是时刻")
        elif duration:
            end_ts = start_ts + _parse_duration(duration, uid)
        else:
            raise ConfigError(f"{uid} 没有 DTEND 或 DURATION")

        if end_ts <= start_ts:
            raise ConfigError(f"{uid} 的结束时间不晚于开始时间")

        place = clean_text(_first(event, "LOCATION") or "") or None
        starts = [start_ts]
        rrule = _first(event, "RRULE")
        if rrule:
            starts = _expand_rrule(
                rrule, start_ts=start_ts, tz_offset=tz_offset, uid=uid
            )

        span = end_ts - start_ts
        for s in starts:
            courses.append(Course(label=summary, start=s, end=s + span, place=place))

    if not courses:
        raise ConfigError("课表里没有识别到任何课程")
    check_total(courses)
    return courses, warnings


# ── 折行与属性 ──────────────────────────────────────────────────────


def _unfold(text: str) -> list[str]:
    """RFC 5545 折行：以空格/Tab 开头的行接到上一行。"""
    raw = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    for line in raw:
        if line[:1] in (" ", "\t") and out:
            out[-1] += line[1:]
        else:
            out.append(line)
    return out


def _prop(line: str) -> tuple[str, dict[str, str], str] | None:
    if ":" not in line:
        return None
    left, value = line.split(":", 1)
    parts = left.split(";")
    name = parts[0].strip().upper()
    params: dict[str, str] = {}
    for part in parts[1:]:
        if "=" in part:
            k, v = part.split("=", 1)
            params[k.strip().upper()] = v.strip()
    return name, params, value


def _events(lines: list[str]) -> list[dict[str, list[tuple[dict[str, str], str]]]]:
    out: list[dict[str, list[tuple[dict[str, str], str]]]] = []
    current: dict[str, list[tuple[dict[str, str], str]]] | None = None
    for line in lines:
        upper = line.strip().upper()
        if upper == "BEGIN:VEVENT":
            current = {}
            continue
        if upper == "END:VEVENT":
            if current is not None:
                out.append(current)
            current = None
            continue
        if current is None:
            continue
        p = _prop(line)
        if p is None:
            continue
        name, params, value = p
        current.setdefault(name, []).append((params, value))
    return out


def _first(event: dict, name: str) -> str | None:
    rows = event.get(name)
    if not rows:
        return None
    return rows[0][1]


# ── 时间 ────────────────────────────────────────────────────────────


def _parse_dt(
    params: dict[str, str], value: str, tz_offset: int, uid: str
) -> tuple[int, bool]:
    """返回 `(Unix 秒, 是否全天)`。"""
    text = (value or "").strip()
    if params.get("VALUE", "").upper() == "DATE" or _DATE_ONLY_RE.match(text):
        return 0, True

    m = _DT_RE.match(text)
    if not m:
        raise ConfigError(f"{uid} 的时间格式不认识：{text!r}")
    date_raw, time_raw, z = m.group(1), m.group(2), m.group(3)
    hh = int(time_raw[0:2])
    mm = int(time_raw[2:4])
    ss = int(time_raw[4:6]) if len(time_raw) == 6 else 0
    y, mo, d = int(date_raw[0:4]), int(date_raw[4:6]), int(date_raw[6:8])

    if z == "Z":
        return int(
            _dt.datetime(y, mo, d, hh, mm, ss, tzinfo=_dt.timezone.utc).timestamp()
        ), False

    tzid = params.get("TZID", "").strip().upper()
    if tzid in _UTC_TZIDS:
        return int(
            _dt.datetime(y, mo, d, hh, mm, ss, tzinfo=_dt.timezone.utc).timestamp()
        ), False
    if tzid in _LOCAL_TZIDS:
        date_str = f"{y:04d}-{mo:02d}-{d:02d}"
        time_str = f"{hh:02d}:{mm:02d}:{ss:02d}"
        return local_ts(date_str, time_str, tz_offset), False

    raise ConfigError(
        f"{uid} 的时区是 {tzid}，本版只支持东八区或 UTC；"
        f"请把日历导出为东八区/UTC 再导入"
    )


def _parse_duration(value: str, uid: str) -> int:
    text = (value or "").strip().upper()
    m = _DURATION_RE.match(text)
    if not m:
        raise ConfigError(f"{uid} 的 DURATION 格式不认识：{value!r}")
    days, hours, minutes, seconds = (int(x or 0) for x in m.groups())
    total = days * 86400 + hours * 3600 + minutes * 60 + seconds
    if total <= 0:
        raise ConfigError(f"{uid} 的 DURATION 是 0")
    return total


# ── RRULE ───────────────────────────────────────────────────────────


def _expand_rrule(value: str, *, start_ts: int, tz_offset: int, uid: str) -> list[int]:
    parts: dict[str, str] = {}
    for chunk in value.split(";"):
        if not chunk:
            continue
        if "=" not in chunk:
            raise ConfigError(f"{uid} 的 RRULE 片段不认识：{chunk!r}")
        k, v = chunk.split("=", 1)
        parts[k.strip().upper()] = v.strip()

    allowed = {"FREQ", "INTERVAL", "BYDAY", "COUNT", "UNTIL", "WKST"}
    unknown = set(parts) - allowed
    if unknown:
        raise ConfigError(f"{uid} 的 RRULE 含本版不支持的键：{sorted(unknown)}")

    if parts.get("FREQ", "").upper() != "WEEKLY":
        raise ConfigError(f"{uid} 只支持 FREQ=WEEKLY")
    if parts.get("INTERVAL", "1") != "1":
        raise ConfigError(f"{uid} 只支持 INTERVAL=1")

    count = parts.get("COUNT")
    until = parts.get("UNTIL")
    if count and until:
        raise ConfigError(f"{uid} 的 RRULE 同时有 COUNT 与 UNTIL，本版不支持")
    if not count and not until:
        raise ConfigError(f"{uid} 的 RRULE 没有 COUNT/UNTIL —— 无限重复，本版不支持")

    byday_raw = parts.get("BYDAY", "")
    if byday_raw:
        byday: list[int] = []
        for token in byday_raw.split(","):
            key = token.strip().upper()
            if key not in _WEEKDAYS:
                raise ConfigError(f"{uid} 的 BYDAY 不支持：{token!r}")
            byday.append(_WEEKDAYS[key])
        byday = sorted(set(byday))
    else:
        byday = []

    # 用 DTSTART 的本地日/时刻作锚。所有 occurrence 都从 start_ts 加整周，
    # 这样时区与时刻都不会漂。
    local = _dt.datetime.fromtimestamp(start_ts + tz_offset, tz=_dt.timezone.utc)
    base_date = local.date()
    if not byday:
        byday = [base_date.weekday()]

    until_ts: int | None = None
    if until:
        until_ts = _parse_until(until, tz_offset, uid)

    max_count = int(count) if count else MAX_EVENT_OCCURRENCES
    if max_count <= 0:
        raise ConfigError(f"{uid} 的 COUNT 必须是正数")
    max_count = min(max_count, MAX_EVENT_OCCURRENCES)

    week_start = base_date - _dt.timedelta(days=base_date.weekday())
    out: list[int] = []
    while len(out) < max_count:
        produced = False
        for wd in byday:
            d = week_start + _dt.timedelta(days=wd)
            if d < base_date:
                continue
            ts = start_ts + (d - base_date).days * 86400
            if until_ts is not None and ts > until_ts:
                return out or [start_ts]
            out.append(ts)
            produced = True
            if len(out) >= max_count:
                break
        if not produced and until_ts is None:
            break
        week_start += _dt.timedelta(days=7)
        if until_ts is not None:
            next_week = start_ts + (week_start - base_date).days * 86400
            if next_week > until_ts:
                break

    return out or [start_ts]


def _parse_until(value: str, tz_offset: int, uid: str) -> int:
    text = value.strip().upper()
    if re.match(r"^\d{8}$", text):
        d = f"{text[0:4]}-{text[4:6]}-{text[6:8]}"
        return day_end_ts(d, tz_offset)
    m = _DT_RE.match(text)
    if not m:
        raise ConfigError(f"{uid} 的 UNTIL 格式不认识：{value!r}")
    date_raw, time_raw, z = m.group(1), m.group(2), m.group(3)
    date_str = f"{date_raw[0:4]}-{date_raw[4:6]}-{date_raw[6:8]}"
    hh, mm = time_raw[0:2], time_raw[2:4]
    ss = time_raw[4:6] if len(time_raw) == 6 else "00"
    if z == "Z":
        y, mo, d = parse_date(date_str, field="UNTIL")
        return int(
            _dt.datetime(
                y, mo, d, int(hh), int(mm), int(ss), tzinfo=_dt.timezone.utc
            ).timestamp()
        )
    return local_ts(date_str, f"{hh}:{mm}:{ss}", tz_offset, field="UNTIL")
