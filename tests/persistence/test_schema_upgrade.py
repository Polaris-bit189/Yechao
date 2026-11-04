"""旧库升级 —— SQLite 启动时应补建新增表，而不是只在库文件不存在时建。"""

from __future__ import annotations

from yechao.bootstrap import Settings, make_app
from yechao.infrastructure.persistence import sqlite_store


def test_旧库启动会补建偏好表(tmp_path) -> None:
    """※ 模拟旧库：文件存在，但里面还没有 `preference_profiles`。

    没有 `ensure_schema` 时，`/api/privacy` 第一次读这张表会 500，
    而 MySQL 那边每次启动都 `CREATE TABLE IF NOT EXISTS` —— 两个后端
    在同一个升级场景下行为必须一致。
    """
    data = tmp_path / "data"
    cfg = tmp_path / "config"
    db = data / "yechao.db"
    data.mkdir(parents=True)
    db.touch()  # 旧库：文件在，表没有

    st = Settings.from_paths(data_dir=data, config_dir=cfg, db_path=db)
    st.ensure_dirs()
    app = make_app(settings=st)
    try:
        conn = sqlite_store.connect(db)
        try:
            row = conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name='preference_profiles'"
            ).fetchone()
            assert row is not None
        finally:
            conn.close()
    finally:
        app.close()
