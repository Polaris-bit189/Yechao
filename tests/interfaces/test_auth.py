"""访问控制的测试 —— 钉住「绑非回环就必须有令牌」。

## 为什么这个文件存在

外部评审指出的 P0：Compose 把宿主端口映射出去，而 API 有 33 个写接口、
零鉴权。只要外层网络可达，`PUT /api/llm` 就能把模型端点改成别人的服务器，
「原文不出本机」这个核心主张当场失效。

所以这里的断言不是「令牌能通过」这种正向用例，而是**反向**的：
**没有令牌时，写接口必须打不开**。

## 判据

- 绑回环 ⇒ 不校验（本机单人工具，三步复现不能多一步）
- 绑非回环 + 没配令牌 ⇒ **拒绝启动**（不是「起来了但全 401」）
- 绑非回环 + 配了令牌 ⇒ 无令牌 401，带令牌通过
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from yechao.interfaces.auth import LOOPBACK, needs_auth


# ── 判据本身 ────────────────────────────────────────────────────────


def test_回环不需要鉴权() -> None:
    """`serve` 的默认形态：绑 127.0.0.1，外网进不来，不该多一步。"""
    for host in LOOPBACK:
        assert needs_auth(host) is False, host
    # `None` / 空串按默认（回环）算 —— 算成「要鉴权」会让默认路径起不来
    assert needs_auth(None) is False
    assert needs_auth("") is False


def test_非回环必须鉴权() -> None:
    """容器发布端口时绑的就是 0.0.0.0 —— 这一档一个都不能漏。"""
    for host in ("0.0.0.0", "::", "192.168.1.10", "1.2.3.4"):
        assert needs_auth(host) is True, host


# ── 装配行为 ────────────────────────────────────────────────────────


def test_绑非回环但没配令牌时拒绝启动(monkeypatch) -> None:
    """**不是**「起来了但全 401」—— 那种服务看起来像鉴权在工作，
    实际是不可用，用户会去查网络，方向全错。"""
    from yechao.domain.errors import ConfigError
    from yechao.interfaces.api import _require_auth_token

    monkeypatch.delenv("YECHAO_AUTH_TOKEN", raising=False)
    with pytest.raises(ConfigError) as exc:
        _require_auth_token("0.0.0.0")
    # 报错里要告诉他怎么生成 —— 否则等于只说「不行」
    assert "YECHAO_AUTH_TOKEN" in str(exc.value)
    assert "secrets.token_urlsafe" in str(exc.value)


def test_令牌太短也拒绝(monkeypatch) -> None:
    """16 字符以下挡掉：`abc123` 这种几秒就能穷举。"""
    from yechao.domain.errors import ConfigError
    from yechao.interfaces.api import _require_auth_token

    monkeypatch.setenv("YECHAO_AUTH_TOKEN", "short")
    with pytest.raises(ConfigError):
        _require_auth_token("0.0.0.0")


# ── 真实请求 ────────────────────────────────────────────────────────


def _app(tmp_path):
    """建一个最小的 App（与 test_api_contract 的 fixture 同一条路）。"""
    from yechao.bootstrap import Settings, make_app
    from yechao.infrastructure.persistence import sqlite_store

    data = tmp_path / "data"
    cfg = tmp_path / "config"
    st = Settings.from_paths(data_dir=data, config_dir=cfg)
    st.ensure_dirs()
    sqlite_store.init_db(st.db_path)
    return make_app(settings=st)


def test_没令牌时写接口打不开(monkeypatch, tmp_path) -> None:
    """拿真实 app 打一次写接口 —— 这是漏洞本身的形状。"""
    monkeypatch.setenv("YECHAO_AUTH_TOKEN", "a" * 32)

    from yechao.interfaces.api import create_app

    api = create_app(_app(tmp_path), bind_host="0.0.0.0")
    client = TestClient(api)

    # 写接口：没有令牌 ⇒ 401
    r = client.post(
        "/api/items/batch-kind",
        json={"item_ids": [1], "kind": "todo"},
    )
    assert r.status_code == 401, f"写接口没被挡住：{r.status_code}"

    # 读接口也一样（日报、条目都在里面）
    r2 = client.get("/api/items")
    assert r2.status_code == 401

    # 健康检查必须放行：容器探活没有令牌
    r3 = client.get("/api/health")
    assert r3.status_code == 200, "健康检查被鉴权挡住了 —— 容器会一直 unhealthy"


def test_带正确令牌能通过(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("YECHAO_AUTH_TOKEN", "b" * 32)

    from yechao.interfaces.api import create_app

    api = create_app(_app(tmp_path), bind_host="0.0.0.0")
    client = TestClient(api)

    r = client.get("/api/items", headers={"Authorization": "Bearer " + "b" * 32})
    assert r.status_code == 200

    # `X-Yechao-Token` 那条备用通道也要通
    r2 = client.get("/api/items", headers={"X-Yechao-Token": "b" * 32})
    assert r2.status_code == 200


def test_错误令牌被拒(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("YECHAO_AUTH_TOKEN", "c" * 32)

    from yechao.interfaces.api import create_app

    api = create_app(_app(tmp_path), bind_host="0.0.0.0")
    client = TestClient(api)

    r = client.get("/api/items", headers={"Authorization": "Bearer " + "d" * 32})
    assert r.status_code == 401


def test_绑回环时不校验(monkeypatch, tmp_path) -> None:
    """默认形态：多一步都不该有。"""
    monkeypatch.delenv("YECHAO_AUTH_TOKEN", raising=False)

    from yechao.interfaces.api import create_app

    api = create_app(_app(tmp_path), bind_host="127.0.0.1")
    client = TestClient(api)
    assert client.get("/api/items").status_code == 200
