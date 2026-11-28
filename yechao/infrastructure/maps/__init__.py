"""地图提供方的装配点。

※ 可替换适配器的**唯一**接线处。未知 provider 直接报错，不回落 OSM ——
「我配了高德但实际在打 OSM」会是一条静默的隐私事故。
"""

from __future__ import annotations

from typing import Any

from yechao.domain.config_models import MapConfig
from yechao.domain.errors import ConfigError
from yechao.infrastructure.maps.osm import OSMProvider


def build_map_provider(cfg: MapConfig, cache: Any) -> Any:
    """按配置建一个 provider。`enabled=false` ⇒ `None`（路线功能 501）。"""
    if not cfg.enabled:
        return None
    if cfg.provider == "osm":
        return OSMProvider(cfg, cache)
    raise ConfigError(
        f"不认识的地图提供方：{cfg.provider!r}；目前只接了 `osm`。"
        f"※ 不回落成 OSM —— 那会让你以为用的是你配的那一家。",
        field="provider",
    )
