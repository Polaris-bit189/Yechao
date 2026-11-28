"""OSM 适配器 —— Nominatim 地理编码 + OSRM 行程矩阵。

## 出网带什么

  · 地理编码：**只有地点文本**（调用方已脱敏），查询键恰好
    `format / limit / accept-language / q`。
  · 行程矩阵：**只有坐标**，查询键恰好 `annotations`。

标题、详情、人物、群名、原因、紧急度都不在这个模块的形状里 ——
调用方没有字段能传进来。

## 失败

HTTP 错误、连接失败、超时、JSON 不合法、坐标越界 ⇒ `MapError`。
**不重试、不退回直线距离**。退化的路线看起来像成功，比失败更危险。

## 缓存

复用 `Cache` 端口；键是哈希，值只有坐标或矩阵。`write_cache=False`
时只读不写（预览用）。本机 `NullCache` = 不缓存。
"""

from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

from yechao.domain.config_models import MapConfig
from yechao.domain.errors import MapError


class OSMProvider:
    """实现 `application.ports.MapProvider`。"""

    name = "osm"
    crs = "WGS84"

    def __init__(
        self,
        cfg: MapConfig,
        cache: Any,
        *,
        opener: Callable[..., Any] | None = None,
        sleep: Callable[[float], None] | None = None,
        monotonic: Callable[[], float] | None = None,
    ) -> None:
        self.cfg = cfg
        self.cache = cache
        self._opener = opener or urllib.request.urlopen
        self._sleep = sleep or time.sleep
        self._monotonic = monotonic or time.monotonic
        self._last_call: float | None = None

    # ── 地理编码 ────────────────────────────────────────────────

    def geocode(self, query: str, *, write_cache: bool = True) -> Any:
        text = (query or "").strip()
        if not text:
            return None

        key = _hash("geocode", self.name, self.crs, text)
        hit = self._cache_get(key)
        if hit is not None and "lat" in hit and "lon" in hit:
            return {"lat": hit["lat"], "lon": hit["lon"], "cached": True}

        params = {
            "format": "jsonv2",
            "limit": "1",
            "accept-language": "zh-CN",
            "q": text,
        }
        base = self.cfg.geocode_url
        sep = "&" if "?" in base else "?"
        url = base + sep + urllib.parse.urlencode(params)
        data = self._get_json(url)

        if not isinstance(data, list) or not data:
            return None
        first = data[0]
        if not isinstance(first, dict):
            raise MapError("地图服务返回的地点形状不认识")
        lat = _coord(first.get("lat"), -90, 90, "纬度")
        lon = _coord(first.get("lon"), -180, 180, "经度")

        if write_cache:
            self._cache_set(
                key,
                {"lat": lat, "lon": lon},
                ttl=self.cfg.geocode_ttl_seconds,
            )
        return {"lat": lat, "lon": lon, "cached": False}

    # ── 行程矩阵 ────────────────────────────────────────────────

    def travel_matrix(
        self,
        points: list[tuple[float, float]],
        mode: str = "",
        *,
        write_cache: bool = True,
    ) -> Any:
        n = len(points)
        if n == 0:
            return {"durations": [], "distances": [], "cached": False}
        if n == 1:
            zero = [[0]]
            return {"durations": zero, "distances": zero, "cached": False}
        if n > self.cfg.max_places:
            raise MapError(
                f"一次最多查询 {self.cfg.max_places} 个地点，现在是 {n} 个"
            )

        profile = (mode or self.cfg.profile).strip()
        if not profile:
            raise MapError("地图 profile 不能为空")
        coords = ";".join(
            f"{_check_float(lon, -180, 180, '经度'):.6f},"
            f"{_check_float(lat, -90, 90, '纬度'):.6f}"
            for lat, lon in points
        )
        key = _hash("matrix", self.name, self.crs, profile, coords)
        hit = self._cache_get(key)
        if hit is not None and "durations" in hit and "distances" in hit:
            return {
                "durations": hit["durations"],
                "distances": hit["distances"],
                "cached": True,
            }

        base = self.cfg.matrix_url.rstrip("/")
        url = (
            f"{base}/table/v1/{urllib.parse.quote(profile)}/{coords}"
            f"?{urllib.parse.urlencode({'annotations': 'duration,distance'})}"
        )
        data = self._get_json(url)
        if not isinstance(data, dict) or data.get("code") != "Ok":
            raise MapError("地图服务没有给出可用的行程矩阵")

        durations = _matrix(data.get("durations"), n, "duration")
        distances = _matrix(data.get("distances"), n, "distance")
        if write_cache:
            self._cache_set(
                key,
                {"durations": durations, "distances": distances},
                ttl=self.cfg.matrix_ttl_seconds,
            )
        return {"durations": durations, "distances": distances, "cached": False}

    # ── HTTP / 缓存 / 限速 ──────────────────────────────────────

    def _get_json(self, url: str) -> Any:
        self._throttle()
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": self.cfg.user_agent,
                "Accept": "application/json",
            },
        )
        try:
            with self._opener(req, timeout=self.cfg.timeout_seconds) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            # ※ 不把 URL 放进错误消息：URL 里带着地点文本。
            raise MapError(f"地图服务返回 HTTP {e.code}") from None
        except TimeoutError:
            raise MapError("地图服务超时") from None
        except urllib.error.URLError as e:
            reason = getattr(e, "reason", "")
            raise MapError(f"地图服务连不上（{reason}）") from None
        except OSError as e:
            raise MapError(f"地图服务连接失败（{e}）") from None

        try:
            return json.loads(raw)
        except (TypeError, ValueError):
            raise MapError("地图服务返回的内容不是 JSON") from None

    def _throttle(self) -> None:
        now = self._monotonic()
        if self._last_call is not None:
            wait = self.cfg.min_interval_seconds - (now - self._last_call)
            if wait > 0:
                self._sleep(wait)
                now = self._monotonic()
        self._last_call = now

    def _cache_get(self, key: str) -> Any | None:
        try:
            raw = self.cache.get(key)
        except Exception:  # noqa: BLE001 - 缓存坏了不能拖垮路线
            return None
        if not raw:
            return None
        try:
            value = json.loads(raw)
        except (TypeError, ValueError):
            return None
        return value if isinstance(value, dict) else None

    def _cache_set(self, key: str, value: Any, *, ttl: int) -> None:
        try:
            self.cache.set(
                key, json.dumps(value, ensure_ascii=False), ttl=ttl
            )
        except Exception:  # noqa: BLE001 - 缓存写失败不影响已经得到的路线
            return None


# ── 纯工具 ──────────────────────────────────────────────────────────


def _hash(*parts: str) -> str:
    text = "|".join(parts)
    return "map:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _coord(value: Any, lo: float, hi: float, label: str) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        raise MapError(f"地图服务返回的{label}不是数字") from None
    if not (lo <= out <= hi):
        raise MapError(f"地图服务返回的{label}越界：{out}")
    return out


def _check_float(value: float, lo: float, hi: float, label: str) -> float:
    out = float(value)
    if not (lo <= out <= hi):
        raise MapError(f"{label}越界：{out}")
    return out


def _matrix(value: Any, n: int, label: str) -> list[list[int | None]]:
    if not isinstance(value, list) or len(value) != n:
        raise MapError(f"地图服务返回的 {label} 矩阵行数不对")
    out: list[list[int | None]] = []
    for row in value:
        if not isinstance(row, list) or len(row) != n:
            raise MapError(f"地图服务返回的 {label} 矩阵列数不对")
        out.append([None if v is None else int(round(float(v))) for v in row])
    return out
