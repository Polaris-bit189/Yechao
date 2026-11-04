"""OSM 适配器 —— 出网只带地点/坐标，失败不编路线。

※ 所有网络都用假 opener；测试不发真实请求。
"""

from __future__ import annotations

import json
import urllib.error
from urllib.parse import parse_qs, urlsplit

import pytest

from yechao.application import ports
from yechao.domain.config_models import MapConfig
from yechao.domain.errors import ConfigError, MapError
from yechao.infrastructure.cache.null_cache import NullCache
from yechao.infrastructure.config.toml_store import TomlConfigStore
from yechao.infrastructure.maps.osm import OSMProvider


class _Resp:
    def __init__(self, payload) -> None:
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self) -> bytes:
        return json.dumps(self.payload).encode("utf-8")


class _Opener:
    def __init__(self, *responses) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, dict, float]] = []

    def __call__(self, req, timeout=None):
        self.calls.append((req.full_url, dict(req.header_items()), timeout))
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        if hasattr(item, "read"):
            return item
        return _Resp(item)


class _MemCache:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.ttls: list[int | None] = []

    def get(self, key: str):
        return self.data.get(key)

    def set(self, key: str, value: str, *, ttl=None):
        self.data[key] = value
        self.ttls.append(ttl)


def _cfg(**kw) -> MapConfig:
    base = dict(
        geocode_url="https://geo.example.test/search",
        matrix_url="https://route.example.test/routed-foot",
        timeout_seconds=5,
        min_interval_seconds=0,
    )
    base.update(kw)
    return MapConfig(**base)


def _provider(opener, cache=None, **kw) -> OSMProvider:
    return OSMProvider(_cfg(**kw), cache or NullCache(), opener=opener)


# ── 地理编码 ────────────────────────────────────────────────────────


def test_地理编码只发地点文本与允许的查询键() -> None:
    op = _Opener([{"lat": "39.900000", "lon": "116.400000"}])
    p = _provider(op)
    out = p.geocode("图书馆门口")

    assert out == {"lat": 39.9, "lon": 116.4, "cached": False}
    url, headers, timeout = op.calls[0]
    q = parse_qs(urlsplit(url).query)
    assert set(q) == {"format", "limit", "accept-language", "q"}
    assert q["q"] == ["图书馆门口"]
    assert "title" not in url and "detail" not in url
    assert timeout == 5
    # `Request.header_items()` 会把键名改成首字母大写 + 其余小写。
    keys = {k.lower(): v for k, v in headers.items()}
    assert keys["user-agent"] == _cfg().user_agent


def test_地理编码缓存命中就不再发请求() -> None:
    op = _Opener([{"lat": "1", "lon": "2"}])
    cache = _MemCache()
    p = _provider(op, cache=cache)
    first = p.geocode("A")
    second = p.geocode("A")
    assert first["cached"] is False
    assert second["cached"] is True
    assert len(op.calls) == 1
    # 缓存键是哈希，不含地点原文
    assert all("A" not in key for key in cache.data)


def test_地理编码无结果返回_None() -> None:
    op = _Opener([])
    assert _provider(op).geocode("不存在的地方") is None


def test_地理编码坐标越界报错() -> None:
    op = _Opener([{"lat": "100", "lon": "0"}])
    with pytest.raises(MapError, match="纬度"):
        _provider(op).geocode("A")


# ── 行程矩阵 ────────────────────────────────────────────────────────


def test_矩阵只发坐标与_annotations() -> None:
    op = _Opener({
        "code": "Ok",
        "durations": [[0, 60], [60, 0]],
        "distances": [[0, 80], [80, 0]],
    })
    p = _provider(op)
    out = p.travel_matrix([(39.9, 116.4), (39.91, 116.41)])

    assert out["durations"] == [[0, 60], [60, 0]]
    assert out["distances"] == [[0, 80], [80, 0]]
    url = op.calls[0][0]
    parts = urlsplit(url)
    assert parts.path.endswith(
        "/table/v1/foot/116.400000,39.900000;116.410000,39.910000"
    )
    q = parse_qs(parts.query)
    assert set(q) == {"annotations"}
    assert q["annotations"] == ["duration,distance"]
    # 地点名不能出现在 URL 里
    assert "图书馆" not in url


def test_矩阵缓存命中不再发请求() -> None:
    op = _Opener({
        "code": "Ok",
        "durations": [[0, 1], [1, 0]],
        "distances": [[0, 1], [1, 0]],
    })
    p = _provider(op, cache=_MemCache())
    p.travel_matrix([(1.0, 2.0), (1.1, 2.1)])
    second = p.travel_matrix([(1.0, 2.0), (1.1, 2.1)])
    assert second["cached"] is True
    assert len(op.calls) == 1


def test_矩阵允许没有路线的_null() -> None:
    op = _Opener({
        "code": "Ok",
        "durations": [[0, None], [None, 0]],
        "distances": [[0, None], [None, 0]],
    })
    out = _provider(op).travel_matrix([(1.0, 2.0), (1.1, 2.1)])
    assert out["durations"][0][1] is None


# ── 失败与限速 ──────────────────────────────────────────────────────


def test_http_错误不把查询串带进消息() -> None:
    op = _Opener(urllib.error.HTTPError("https://geo.example.test", 429, "x", {}, None))
    with pytest.raises(MapError, match="429") as e:
        _provider(op).geocode("图书馆门口")
    assert "图书馆" not in str(e.value)


def test_连不上报_MapError() -> None:
    op = _Opener(urllib.error.URLError("boom"))
    with pytest.raises(MapError, match="连不上"):
        _provider(op).geocode("A")


def test_非_json_报_MapError() -> None:
    class _Bad(_Resp):
        def read(self):
            return b"<html>"

    op = _Opener()
    op.responses = [_Bad({})]
    with pytest.raises(MapError, match="JSON"):
        _provider(op).geocode("A")


def test_两次请求之间限速() -> None:
    op = _Opener(
        [{"lat": "1", "lon": "2"}],
        [{"lat": "3", "lon": "4"}],
    )
    slept: list[float] = []
    times = iter([0.0, 0.2, 1.0])
    p = OSMProvider(
        _cfg(min_interval_seconds=1.0),
        NullCache(),
        opener=op,
        sleep=lambda s: slept.append(s),
        monotonic=lambda: next(times),
    )
    p.geocode("A")
    p.geocode("B")
    assert slept and abs(slept[0] - 0.8) < 1e-9


def test_实现满足地图端口() -> None:
    assert isinstance(OSMProvider(_cfg(), NullCache()), ports.MapProvider)


# ── 配置 ────────────────────────────────────────────────────────────


def test_map_配置缺失用默认值(tmp_path) -> None:
    cfg = TomlConfigStore(tmp_path)
    out = cfg.map()
    assert out.provider == "osm"
    assert out.enabled is True


def test_map_配置可覆盖且拒绝未知键(tmp_path) -> None:
    cfg = TomlConfigStore(tmp_path)
    cfg.set_settings({"map": {"provider": "osm", "timeout_seconds": 3}})
    assert cfg.map().timeout_seconds == 3

    cfg.set_settings({"map": {"provider": "osm", "typo": 1}})
    with pytest.raises(ConfigError, match="typo"):
        cfg.map()
