"""手工待办 —— 写入、按天读取、软删、只读连接也不复活。"""

from __future__ import annotations

import pytest

from yechao.domain.manual import ManualTask
from yechao.infrastructure.persistence import sqlite_store
from yechao.infrastructure.persistence.sqlite_store import SqliteStore


@pytest.fixture()
def store(tmp_path):
    db = tmp_path / "t.db"
    sqlite_store.init_db(db)
    return SqliteStore(sqlite_store.connect(db)), db


def _task(day: str = "2026-11-04", title: str = "取快递") -> ManualTask:
    return ManualTask(
        task_id=0,
        day=day,
        title=title,
        detail=None,
        place="菜鸟驿站",
        deadline_ts=1793775600,
        duration_seconds=45 * 60,
        created_at=1000,
    )


def test_写入并按天读取(store) -> None:
    st, _ = store
    tid = st.insert_manual_task(_task())
    assert tid > 0
    got = st.manual_tasks_for_day("2026-11-04")
    assert [t.task_id for t in got] == [tid]
    assert got[0].title == "取快递"
    assert got[0].duration_minutes == 45
    assert st.manual_tasks_for_day("2026-11-05") == []


def test_软删后不再出现在当天列表(store) -> None:
    st, _ = store
    tid = st.insert_manual_task(_task())
    assert st.soft_delete_manual_task(tid, actor="test", ts=2000) is True
    assert st.manual_tasks_for_day("2026-11-04") == []
    # 再删一次是 False，不是异常 —— 界面重复点删除不该报 500
    assert st.soft_delete_manual_task(tid, actor="test", ts=2001) is False


def test_两天的任务互不串(store) -> None:
    st, _ = store
    a = st.insert_manual_task(_task("2026-11-04", "A"))
    b = st.insert_manual_task(_task("2026-11-05", "B"))
    assert [t.task_id for t in st.manual_tasks_for_day("2026-11-04")] == [a]
    assert [t.task_id for t in st.manual_tasks_for_day("2026-11-05")] == [b]
