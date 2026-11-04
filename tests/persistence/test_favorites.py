"""收藏与「移出今日安排」的存储。"""

from __future__ import annotations

import pytest

from yechao.infrastructure.persistence import sqlite_store
from yechao.infrastructure.persistence.sqlite_store import SqliteStore


@pytest.fixture()
def store(tmp_path):
    db = tmp_path / "t.db"
    sqlite_store.init_db(db)
    return SqliteStore(sqlite_store.connect(db))


def test_收藏_按天读取_取消后不再出现(store) -> None:
    store.add_favorite(11, "2026-11-04", 1000)
    store.add_favorite(12, "2026-11-05", 1001)
    assert [r["item_id"] for r in store.favorites_for_day("2026-11-04")] == [11]
    assert store.favorite_item_ids() == {11, 12}
    assert store.remove_favorite(11) is True
    assert store.favorites_for_day("2026-11-04") == []
    assert store.favorite_item_ids() == {12}
    assert store.remove_favorite(11) is False


def test_重新收藏会激活旧行并更新日期(store) -> None:
    store.add_favorite(11, "2026-11-04", 1000)
    store.remove_favorite(11)
    store.add_favorite(11, "2026-11-06", 2000)
    rows = store.favorites_for_day("2026-11-06")
    assert [r["item_id"] for r in rows] == [11]


def test_移出安排按天记录且可重复写(store) -> None:
    store.exclude_from_schedule("2026-11-04", "item:11", 1000)
    store.exclude_from_schedule("2026-11-04", "course:0:123", 1001)
    store.exclude_from_schedule("2026-11-04", "item:11", 1002)  # 幂等
    assert store.excluded_for_day("2026-11-04") == {"item:11", "course:0:123"}
    assert store.excluded_for_day("2026-11-05") == set()
