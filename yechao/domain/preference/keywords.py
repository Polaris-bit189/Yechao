"""主题键脱敏校验 —— 关键词主题只能来自已脱敏的短词。

长度为 2–12 个字符，且不得是纯数字串、邮箱、电话号码、URL 或账号形态。
校验失败时返回稳定原因码；绝不静默改写成另一个词。
"""

from __future__ import annotations

import re
import unicodedata

THEME_MIN_CHARS = 2
THEME_MAX_CHARS = 12

_PURE_DIGITS = re.compile(r"^\d+$")
_PHONE = re.compile(r"^[+\d][\d\s\-()]{6,}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_URL = re.compile(r"(://|^www\.)", re.IGNORECASE)
_ACCOUNT = re.compile(r"^[A-Za-z]{0,4}\d{4,}[A-Za-z]?$")
_SPLIT = re.compile(r"[\s\u3000,，。;；、:：!！?？()（）\[\]【】<>《》\"'“”‘’/\\|]+")


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", str(text)).strip()


def theme_key_error(text: str, known_names: object = ()) -> str | None:
    """返回失败原因码；合法时返回 `None`。"""
    s = _normalize(text)
    if not s:
        return "empty"
    if len(s) < THEME_MIN_CHARS:
        return "too_short"
    if len(s) > THEME_MAX_CHARS:
        return "too_long"
    if _EMAIL.match(s):
        return "email"
    if _URL.search(s):
        return "url"
    if _PURE_DIGITS.match(s):
        # 11 位手机号与普通账号都是纯数字，按形态给出更可定位的原因码。
        if len(s) == 11 and s.startswith("1"):
            return "phone"
        if len(s) >= 4:
            return "account"
        return "pure_digits"
    if _PHONE.match(s):
        return "phone"
    if _ACCOUNT.match(s):
        return "account"
    names = {_normalize(n) for n in (known_names or ()) if str(n).strip()}
    if s in names:
        return "known_name"
    return None


def is_valid_theme_key(text: str, known_names: object = ()) -> bool:
    return theme_key_error(text, known_names) is None


def candidate_themes(
    title: str,
    detail: str | None = None,
    *,
    keywords: object = (),
    known_names: object = (),
    limit: int = 10,
) -> list[str]:
    """从标题/详情里挑出**已脱敏**的候选主题词。

    这里只做轻量切分：不引入分词依赖，每条主题都能指回原文；过长或像
    个人信息的 token 一律丢弃，而不是截断或改写。
    """
    out: list[str] = []
    seen: set[str] = set()

    def add(raw: str) -> None:
        s = _normalize(raw)
        if not s or s in seen:
            return
        if theme_key_error(s, known_names) is not None:
            return
        seen.add(s)
        out.append(s)

    for t in _SPLIT.split(str(title or "")):
        add(t)
    for t in _SPLIT.split(str(detail or "")):
        add(t)
    for t in keywords or ():
        add(str(t))
    return out[:limit]
