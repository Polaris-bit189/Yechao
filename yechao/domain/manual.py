"""手工待办 —— 用户直接输入的一条「今天要做」。

## 为什么单独一个值对象

抽取出来的 `Item` 有来源消息、核验旗标、软删状态；手工待办**没有源文**，
也不经过核验闸门。把它硬塞进 `Item` 会让「这条有没有依据」这个问题
失去意义 —— 而那是抽取流水线最核心的一条判据。

## 时间口径

  · `day`：它属于哪一天（`YYYY-MM-DD`，项目本地日）。
  · `deadline_ts`：可选。没有截止日 = 这一天内做完，排期时用当天结束。
  · `duration_seconds`：用户填的「要做多久」。排期必须尊重它，不能再用
    固定的 30 分钟估算盖掉。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from yechao.domain.errors import ValidationError

_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

#: 手工待办时长的上下限。1 分钟以下没有排期意义；24 小时以上不是「今天要做」。
MIN_DURATION_SECONDS = 60
MAX_DURATION_SECONDS = 24 * 3600


@dataclass(frozen=True)
class ManualTask:
    """用户手工输入的一条待办。

    ※ `deleted` 是软删标记：行留着，下一轮抽取也不会碰它（它本来就不在
    抽取流水线里）。界面按它过滤，后台仍能审计。
    """

    task_id: int
    day: str
    title: str
    detail: str | None
    place: str | None
    deadline_ts: int | None
    duration_seconds: int
    created_at: int = 0
    deleted: bool = False

    def __post_init__(self) -> None:
        title = (self.title or "").strip()
        if not title:
            raise ValidationError("待办标题不能为空", field="title")
        if not _DAY_RE.match(str(self.day or "")):
            raise ValidationError(
                f"day 必须是 YYYY-MM-DD（现在写的是 {self.day!r}）", field="day"
            )
        if not (MIN_DURATION_SECONDS <= int(self.duration_seconds) <= MAX_DURATION_SECONDS):
            raise ValidationError(
                f"预计时长必须在 {MIN_DURATION_SECONDS // 60} 分钟到 "
                f"{MAX_DURATION_SECONDS // 3600} 小时之间",
                field="duration_minutes",
            )
        if self.deadline_ts is not None and int(self.deadline_ts) <= 0:
            raise ValidationError(
                "截止时间必须是有效的 Unix 秒", field="deadline_ts"
            )

    @property
    def duration_minutes(self) -> int:
        return max(1, int(round(self.duration_seconds / 60)))
