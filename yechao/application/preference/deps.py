"""偏好用例的依赖包。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

#: 画像分析只互斥自己，不参与 `any_job_running` 的全局判忙。
PREFERENCE_LOCK_NAME = "preference_rebuild_lock"


@dataclass
class PreferenceDeps:
    #: 读写仓储。
    signals: Any
    #: 只读仓储。
    reader: Any
    #: 候选条目仓储。
    catalog: Any
    #: 条目仓储（校验条目存在/已删）。
    items: Any
    #: `ConfigStore`（偏好设置与展示名）。
    config: Any
    #: `Cache` 端口。
    cache: Any
    #: 可选的偏好模型客户端。
    model: Any
    #: `EgressAudit`。
    audit: Any
    #: `Clock`。
    clock: Any
    #: `PreferenceLock`。
    lock: Any
    #: `PrivacyProtocolStore`。
    protocol: Any
