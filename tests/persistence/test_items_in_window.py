"""`items_in_window` —— 待做栏/路线专用的并集查询。

判据是 `start_ts` **或** `deadline_ts` 落在 `[since, until)`：
只有开始时刻、没有截止日的到场条目必须能被查到；已软删的条目必须不出现。
"""

from __future__ import annotations

import pytest

from yechao.domain.models import Item, PendingMessage, SourceRef
from yechao.infrastructure.persistence import sqlite_store
from yechao.infrastructure.persistence.sqlite_store import SqliteStore


@pytest.fixture()
def store(tmp_path):
    db = tmp_path / "t.db"
    sqlite_store.init_db(db)
    return SqliteStore(sqlite_store.connect(db)), db


def _item(**kw) -> Item:
    base = dict(
        item_id=0, kind="attend", kind_label="要到场",
        title="测试条目", detail=None, event_ts=1000, deadline_ts=None,
        group_id=1, group_name="群1", actor=None, actor_account=None,
        place=None, amount=None, links=(), source_count=1, start_ts=None,
        start_supported=True, deadline_supported=True,
    )
    base.update(kw)
    return Item(**base)


@pytest.fixture()
def seeded(store):
    st, _ = store
    st.upsert_messages([
        PendingMessage(msg_id=i, group_id=1, ts=1000 + i, sender="s", content=f"内容{i}")
        for i in range(1, 7)
    ])
    items = [
        _item(title="只有开始", start_ts=2_000, deadline_ts=None),       # 命中 start
        _item(title="只有截止", start_ts=None, deadline_ts=3_000),       # 命中 deadline
        _item(title="两个都在窗口", start_ts=2_500, deadline_ts=3_500),  # 命中（只一次）
        _item(title="窗口外", start_ts=9_000, deadline_ts=9_500),        # 不命中
    ]
    srcs = [SourceRef(item_id=0, msg_id=i, quote="") for i in range(1, 5)]
    ids = st.insert_items(items, srcs)
    return st, ids


def test_并集返回开始时刻或截止日命中的条目(seeded) -> None:
    st, ids = seeded
    got = st.items_in_window(since=1_000, until=4_000)
    assert {i.title for i in got} == {"只有开始", "只有截止", "两个都在窗口"}
    assert len({i.item_id for i in got}) == len(got)
    assert set(i.item_id for i in got) == {ids[0], ids[1], ids[2]}


def test_窗口是左闭右开(seeded) -> None:
    st, ids = seeded
    # since 正好等于 start_ts ⇒ 命中；until 正好等于 start_ts ⇒ 不命中
    assert [i.item_id for i in st.items_in_window(since=2_000, until=2_001)] == [ids[0]]
    assert st.items_in_window(since=1_999, until=2_000) == []


def test_软删的条目不出现在窗口里(seeded) -> None:
    st, ids = seeded
    st.soft_delete(ids[0], actor="test")
    got = st.items_in_window(since=1_000, until=4_000)
    assert ids[0] not in {i.item_id for i in got}
