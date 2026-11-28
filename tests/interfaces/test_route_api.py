"""路线 API —— 预览零出网、确认才出网、409/424/501 分得开。

※ 用真 uvicorn + 标准库客户端；地图 provider 是假实现，不联网。
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request

import pytest
import uvicorn

from yechao.bootstrap import Settings, make_app
from yechao.domain.config_models import MapConfig
from yechao.domain.conflicts import Course
from yechao.domain.errors import MapError
from yechao.domain.models import Item, PendingMessage, SourceRef
from yechao.infrastructure.persistence import sqlite_store
from yechao.interfaces.api import create_app


class _FakeMap:
    name = "osm"
    cfg = MapConfig(min_interval_seconds=0)

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[str, object]] = []

    def geocode(self, query: str, *, write_cache: bool = True):
        self.calls.append(("geocode", query))
        if self.fail:
            raise MapError("地图服务挂了")
        base = 39.90 + (len(query) % 10) / 1000
        return {"lat": base, "lon": 116.40, "cached": False}

    def travel_matrix(self, points, mode: str = "", *, write_cache: bool = True):
        self.calls.append(("matrix", len(points)))
        if self.fail:
            raise MapError("地图服务挂了")
        n = len(points)
        zero = [[0 if i == j else 120 for j in range(n)] for i in range(n)]
        return {"durations": zero, "distances": zero, "cached": False}


def _client(base: str):
    class C:
        def req(self, method, path, body=None):
            data = None
            headers = {}
            if body is not None:
                data = json.dumps(body).encode()
                headers["Content-Type"] = "application/json"
            r = urllib.request.Request(
                base + path, data=data, headers=headers, method=method
            )
            try:
                with urllib.request.urlopen(r, timeout=20) as resp:
                    raw = resp.read()
                    return resp.status, _json(raw)
            except urllib.error.HTTPError as e:
                return e.code, _json(e.read())

        def get(self, p):
            return self.req("GET", p)

        def post(self, p, b=None):
            return self.req("POST", p, b if b is not None else {})

    return C()


def _json(raw: bytes):
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return raw.decode("utf-8", errors="replace")


@pytest.fixture()
def route_client(tmp_path):
    data = tmp_path / "data"
    cfg = tmp_path / "config"
    st = Settings.from_paths(data_dir=data, config_dir=cfg)
    st.ensure_dirs()
    sqlite_store.init_db(st.db_path)

    app_obj = make_app(settings=st)
    fake = _FakeMap()
    app_obj.map = fake

    day = app_obj.clock.today()
    since, _ = app_obj.clock.range_of_day(day)
    app_obj.store.upsert_messages([
        PendingMessage(msg_id=1, group_id=1, ts=since + 3600, sender="s", content="通知"),
        PendingMessage(msg_id=2, group_id=1, ts=since + 3700, sender="s", content="通知"),
    ])

    def item(iid, kind, title, *, start=None, deadline=None, place=None):
        return Item(
            item_id=0, kind=kind, kind_label="", title=title, detail="详情不出网",
            event_ts=since + 3600, deadline_ts=deadline, group_id=1, group_name="",
            actor="张三", actor_account=101, place=place, amount=None, links=(),
            source_count=1, start_ts=start,
            deadline_supported=deadline is not None,
            start_supported=start is not None,
        )

    app_obj.store.insert_items(
        [
            item(0, "attend", "图书馆集合", start=since + 14 * 3600, place="图书馆门口"),
            item(0, "todo", "交材料", deadline=since + 17 * 3600, place="教务处"),
        ],
        [SourceRef(0, 1, "q"), SourceRef(0, 2, "q")],
    )
    app_obj.write_courses([
        Course("高等数学", since + 10 * 3600, since + 11 * 3600, "教三")
    ])

    api = create_app(app_obj)
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(api, host="127.0.0.1", port=port, log_level="critical")
    )
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    else:
        pytest.fail("服务没起来")

    yield _client(f"http://127.0.0.1:{port}"), app_obj, fake, day
    server.should_exit = True


def _free_port() -> int:
    import socket

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def test_预览不出网(route_client) -> None:
    client, _app, fake, day = route_client
    st, body = client.post("/api/routes/plan", {"day": day, "confirm": False})
    assert st == 200
    assert body["needs_confirmation"] is True
    assert body["provider"] == "osm"
    assert body["fingerprint"]
    assert set(body["outbound_queries"]) == {"图书馆门口", "教务处", "教三"}
    assert body["outbound_fields"] == ["脱敏后的地点文字", "坐标"]
    assert fake.calls == []


def test_确认缺_fingerprint_回_400(route_client) -> None:
    client, _app, fake, day = route_client
    st, body = client.post("/api/routes/plan", {"day": day, "confirm": True})
    assert st == 400
    assert "fingerprint" in body["detail"]
    assert fake.calls == []


def test_确认后出网并返回时间线(route_client) -> None:
    client, _app, fake, day = route_client
    _, preview = client.post("/api/routes/plan", {"day": day, "confirm": False})
    st, body = client.post(
        "/api/routes/plan",
        {"day": day, "confirm": True, "fingerprint": preview["fingerprint"]},
    )
    assert st == 200
    assert body["status"] in ("ok", "partial")
    kinds = [s["kind"] for s in body["stops"]]
    assert "course" in kinds and "attend" in kinds and "todo" in kinds
    assert fake.calls and any(c[0] == "matrix" for c in fake.calls)
    blob = json.dumps(fake.calls, ensure_ascii=False)
    assert "详情不出网" not in blob and "图书馆集合" not in blob

    entries = _app.audit.read_all()
    assert {e["surface"] for e in entries} == {"map_geocode", "map_route"}
    audit_blob = json.dumps(entries, ensure_ascii=False)
    assert "图书馆门口" not in audit_blob
    assert "39.9" not in audit_blob


def test_日程变了回_409(route_client) -> None:
    client, app_obj, fake, day = route_client
    _, preview = client.post("/api/routes/plan", {"day": day, "confirm": False})
    since, _ = app_obj.clock.range_of_day(day)
    app_obj.write_courses([
        Course("换了一节课", since + 12 * 3600, since + 13 * 3600, "教四")
    ])
    st, body = client.post(
        "/api/routes/plan",
        {"day": day, "confirm": True, "fingerprint": preview["fingerprint"]},
    )
    assert st == 409
    assert "重新预览" in body["detail"]
    assert fake.calls == []


def test_地图失败回_424_而不是_5xx(route_client) -> None:
    client, app_obj, fake, day = route_client
    app_obj.map = _FakeMap(fail=True)
    _, preview = client.post("/api/routes/plan", {"day": day, "confirm": False})
    st, body = client.post(
        "/api/routes/plan",
        {"day": day, "confirm": True, "fingerprint": preview["fingerprint"]},
    )
    assert st == 424
    assert "地图" in body["detail"]


def test_地图未启用回_501(route_client) -> None:
    client, app_obj, _fake, day = route_client
    app_obj.map = None
    st, body = client.post("/api/routes/plan", {"day": day, "confirm": False})
    assert st == 501
    assert "地图" in body["detail"]


# ── 手工待办 ────────────────────────────────────────────────────────


def test_手工待办_创建_出现在今日_删除(route_client) -> None:
    client, _app, _fake, day = route_client
    st, task = client.post(
        "/api/manual-tasks",
        {"title": "取快递", "duration_minutes": 45, "place": "教务处", "day": day},
    )
    assert st == 200
    assert task["task_id"] > 0
    assert task["duration_minutes"] == 45

    _, today = client.get(f"/api/today?day={day}")
    assert any(
        t["task_id"] == task["task_id"] and t["title"] == "取快递"
        for t in today["manual_tasks"]
    )

    st, _ = client.req("DELETE", f"/api/manual-tasks/{task['task_id']}")
    assert st == 200
    _, today = client.get(f"/api/today?day={day}")
    assert all(t["task_id"] != task["task_id"] for t in today["manual_tasks"])


def test_手工待办_截止时间不在当天_400(route_client) -> None:
    client, app_obj, _fake, day = route_client
    since, _ = app_obj.clock.range_of_day(day)
    st, body = client.post(
        "/api/manual-tasks",
        {
            "title": "A",
            "duration_minutes": 30,
            "day": day,
            "deadline_ts": since + 24 * 3600,
        },
    )
    assert st == 400
    assert "截止时间" in body["detail"]


def test_手工待办参与路线且尊重时长(route_client) -> None:
    client, app_obj, fake, day = route_client
    since, _ = app_obj.clock.range_of_day(day)
    st, task = client.post(
        "/api/manual-tasks",
        {
            "title": "取快递",
            "duration_minutes": 45,
            "place": "教务处",
            "deadline_ts": since + 18 * 3600,
            "day": day,
        },
    )
    assert st == 200

    _, preview = client.post("/api/routes/plan", {"day": day, "confirm": False})
    st, body = client.post(
        "/api/routes/plan",
        {"day": day, "confirm": True, "fingerprint": preview["fingerprint"]},
    )
    assert st == 200
    manual = [s for s in body["stops"] if s["kind"] == "manual"]
    assert len(manual) == 1
    assert manual[0]["end"] - manual[0]["start"] == 45 * 60
    assert manual[0]["label"] == "取快递"
    assert fake.calls


# ── 收藏 / 移出安排 ────────────────────────────────────────────────


def _today_item_id(client, day: str) -> int:
    _, today = client.get(f"/api/today?day={day}")
    return int(today["entries"][0]["item"]["item_id"])


def test_收藏_出现在今日_取消后消失(route_client) -> None:
    client, _app, _fake, day = route_client
    item_id = _today_item_id(client, day)

    st, body = client.post("/api/favorites", {"item_id": item_id})
    assert st == 200
    assert body["item_id"] == item_id
    assert body["day"] == day

    _, ids = client.get("/api/favorites")
    assert item_id in ids["item_ids"]
    _, today = client.get(f"/api/today?day={day}")
    assert any(i["item_id"] == item_id for i in today["favorites"])

    st, _ = client.req("DELETE", f"/api/favorites/{item_id}")
    assert st == 200
    _, ids = client.get("/api/favorites")
    assert item_id not in ids["item_ids"]


def test_收藏的非待办条目也进入路线(route_client) -> None:
    client, app_obj, _fake, day = route_client
    since, _ = app_obj.clock.range_of_day(day)
    from yechao.domain.models import Item, SourceRef

    ids = app_obj.store.insert_items(
        [
            Item(
                item_id=0, kind="know", kind_label="", title="收藏讲座",
                detail=None, event_ts=since + 3600, deadline_ts=None,
                group_id=1, group_name="", actor=None, actor_account=None,
                place="报告厅", amount=None, links=(), source_count=1,
                start_ts=since + 16 * 3600, start_supported=True,
                deadline_supported=False,
            )
        ],
        [SourceRef(0, 1, "q")],
    )
    item_id = ids[0]
    st, _ = client.post("/api/favorites", {"item_id": item_id})
    assert st == 200

    _, preview = client.post("/api/routes/plan", {"day": day, "confirm": False})
    st, plan = client.post(
        "/api/routes/plan",
        {"day": day, "confirm": True, "fingerprint": preview["fingerprint"]},
    )
    assert st == 200
    assert any(s["label"] == "收藏讲座" for s in plan["stops"])


def test_移出安排后重排不再回来(route_client) -> None:
    client, app_obj, _fake, day = route_client
    item_id = _today_item_id(client, day)
    key = f"item:{item_id}"

    _, preview = client.post("/api/routes/plan", {"day": day, "confirm": False})
    _, plan = client.post(
        "/api/routes/plan",
        {"day": day, "confirm": True, "fingerprint": preview["fingerprint"]},
    )
    assert any(s["key"] == key for s in plan["stops"])

    st, _ = client.post("/api/schedule/exclude", {"day": day, "key": key})
    assert st == 200

    _, preview = client.post("/api/routes/plan", {"day": day, "confirm": False})
    _, plan = client.post(
        "/api/routes/plan",
        {"day": day, "confirm": True, "fingerprint": preview["fingerprint"]},
    )
    assert all(s["key"] != key for s in plan["stops"])
    # 源条目还在今日待做里 —— 移出的只是这一天的安排
    _, today = client.get(f"/api/today?day={day}")
    assert any(e["item"]["item_id"] == item_id for e in today["entries"])


def test_移出手工待办会直接删除(route_client) -> None:
    client, _app, _fake, day = route_client
    st, task = client.post(
        "/api/manual-tasks",
        {"title": "临时事", "duration_minutes": 30, "place": "教务处", "day": day},
    )
    assert st == 200
    st, _ = client.post(
        "/api/schedule/exclude",
        {"day": day, "key": f"manual:{task['task_id']}"},
    )
    assert st == 200
    _, today = client.get(f"/api/today?day={day}")
    assert all(t["task_id"] != task["task_id"] for t in today["manual_tasks"])
