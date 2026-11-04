"""偏好接口的真实 HTTP 形状。"""

from __future__ import annotations

import asyncio
import pytest
from fastapi.testclient import TestClient

from yechao.bootstrap import Settings, make_app
from yechao.domain.models import Item, PendingMessage, SourceRef
from yechao.interfaces.api import create_app

#: 沙箱会拦截本机 socketpair；Selector 事件循环不需要它。
if hasattr(asyncio, "WindowsSelectorEventLoopPolicy"):
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


@pytest.fixture()
def client(tmp_path) -> TestClient:
    st = Settings.from_paths(data_dir=tmp_path / "data", config_dir=tmp_path / "config")
    st.ensure_dirs()
    app_obj = make_app(settings=st)
    now = app_obj.clock.now()

    messages = [
        PendingMessage(
            msg_id=1,
            group_id=1,
            ts=now - 100,
            sender="某人",
            content="交材料",
            source="qq",
        ),
        PendingMessage(
            msg_id=2,
            group_id=2,
            ts=now - 200,
            sender="某人",
            content="活动",
            source="qq",
        ),
    ]
    app_obj.store.upsert_messages(messages)

    def item(title, kind="todo", deadline=None, group=1):
        return Item(
            item_id=0,
            kind=kind,
            kind_label="",
            title=title,
            detail="详情",
            event_ts=now - 100,
            deadline_ts=deadline,
            group_id=group,
            group_name="",
            actor="某人",
            actor_account=101,
            place="图书馆",
            amount=None,
            links=(),
            source_count=1,
            deadline_supported=deadline is not None,
        )

    app_obj.store.insert_items(
        [item("交材料", deadline=now + 3600), item("周末活动", kind="attend", group=2)],
        [SourceRef(0, 1, "交材料"), SourceRef(0, 2, "周末活动")],
    )
    return TestClient(create_app(app_obj))


def _signal(client, event_id: str, **extra):
    payload = {
        "client_event_id": event_id,
        "item_id": 1,
        "signal_type": "interested",
        "source_surface": "recommend",
    }
    payload.update(extra)
    return client.post("/api/preference/signals", json=payload)


def test_未同意时推荐按时间排序且给提示(client) -> None:
    response = client.get("/api/recommendations")
    assert response.status_code == 200
    body = response.json()
    assert body["personalized"] is False
    assert body["reason_text"] == "需先同意隐私协议"


def test_同意_反馈_画像_推荐闭环(client) -> None:
    assert (
        client.post("/api/preference/consent", json={"version": "1.0"}).status_code
        == 200
    )
    receipt = _signal(client, "c-1")
    assert receipt.status_code == 200
    assert receipt.json()["recorded"] is True

    profile = client.get("/api/preference/profile").json()
    assert profile["profile_version"] >= 1
    assert profile["dimensions"]

    body = client.get("/api/recommendations?limit=2").json()
    assert body["personalized"] is True
    assert [it["rank"] for it in body["items"]] == list(
        range(1, len(body["items"]) + 1)
    )


def test_同一客户端事件只记一次(client) -> None:
    client.post("/api/preference/consent", json={"version": "1.0"})
    first = _signal(client, "c-dup").json()
    second = _signal(client, "c-dup").json()
    assert first["signal_id"] == second["signal_id"]
    assert second["deduped"] is True


def test_未同意写信号返回403(client) -> None:
    response = _signal(client, "c-2")
    assert response.status_code == 403


def test_非法设置字段级错误(client) -> None:
    response = client.put("/api/preference/settings", json={"page_size": 99})
    assert response.status_code == 400
    body = response.json()
    assert body["field"] == "page_size"
    assert body["allowed_range"] == "1 ~ 50"


def test_清空画像与导出不含原文(client) -> None:
    client.post("/api/preference/consent", json={"version": "1.0"})
    _signal(client, "c-3")
    exported = client.get("/api/preference/export").json()
    assert exported["privacy_note"] == "不含原文与个人信息"
    assert "交材料" not in str(exported)

    reset = client.post("/api/preference/reset", json={"confirm": "清空画像"})
    assert reset.status_code == 200
    assert reset.json()["cleared"] is True
    assert client.get("/api/preference/profile").json()["status"] == "cold_start"


def test_手动刷新限流(client) -> None:
    client.post("/api/preference/consent", json={"version": "1.0"})
    assert client.get("/api/recommendations?refresh=1").status_code == 200
    second = client.get("/api/recommendations?refresh=1")
    assert second.status_code == 429
    assert second.headers.get("Retry-After") is not None
