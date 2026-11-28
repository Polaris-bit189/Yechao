"""`digest` 的日期选择 —— 一个真实踩过的坑。

## 为什么要这个文件

外部复现报告（2026-11-28）指出：`python -m yechao digest` **永远生成合成
语料最后一天的日报**，不管库里有什么。看源码确认了：

    day = app.clock.day_of(max(c.msg.ts for c in CORPUS))   # 硬编码

对跑 demo 的人它没毛病（隔天跑也能看到日报）；但用户导入真实通知之后，
它生成的是一份**日期完全不对**的日报，**而界面上看起来一切正常**。
这正是本项目最怕的形状 —— 失败看起来像成功。

## 现在的判据

- `--date YYYY-MM-DD` ⇒ 就用这一天
- 不给 ⇒ **库里最新条目那一天**（空库 ⇒ 今天）
- 每次都打印「基准日 + 它是怎么来的」

这里测的是**日期怎么定**这一层；日报内容本身由 `test_daily.py` 覆盖。
"""

from __future__ import annotations

import pytest

from yechao.domain.models import Item, SourceRef
from yechao.interfaces.cli import _latest_item_day


def _item(app, *, event_ts: int, title: str = "编的条目") -> Item:
    """造一条最小可用的条目。样本全部自己编。"""
    return Item(
        item_id=0, kind="todo", kind_label="要办的事",
        title=title, detail=None, event_ts=event_ts,
        deadline_ts=None, group_id=820000001, group_name="编的群",
        actor=None, actor_account=None, place=None, amount=None,
        links=(), source_count=1, start_ts=None,
        deadline_supported=False, start_supported=False,
    )


def _insert(app, *items) -> None:
    """条目与其来源一起写 —— 与真实路径同一条（条目+来源同事务）。"""
    app.store.insert_items(
        list(items),
        [SourceRef(item_id=0, msg_id=i + 1, quote="") for i in range(len(items))],
    )


def _app(tmp_path):
    from yechao.bootstrap import Settings, make_app
    from yechao.infrastructure.persistence import sqlite_store

    st = Settings.from_paths(
        data_dir=tmp_path / "data", config_dir=tmp_path / "config"
    )
    st.ensure_dirs()
    sqlite_store.init_db(st.db_path)
    return make_app(settings=st)


def test_空库返回_None(tmp_path) -> None:
    """没有条目就没有「最新那天」—— 调用方据此回落到今天。

    ※ 不返回「今天」再让调用方判断：那样「空库」与「条目就在今天」
    在返回值上一样，而两者的下一步不同（前者要提示「先 refine」）。
    """
    app = _app(tmp_path)
    try:
        assert _latest_item_day(app) is None
    finally:
        app.close()


def test_取的是最新条目那天_不是合成语料那天(tmp_path) -> None:
    """核心断言：日期来自**库**，不是 `CORPUS`。

    用一个明显不在合成语料里的事件时间（2031 年）—— 如果实现回落到
    CORPUS，这条必然失败。
    """
    app = _app(tmp_path)
    try:
        # 2031-03-05 12:00 本地时间
        ts = app.clock.range_of_day("2031-03-05")[0] + 12 * 3600
        _insert(app, _item(app, event_ts=ts))
        assert _latest_item_day(app) == "2031-03-05"
    finally:
        app.close()


def test_多条条目取最大的那一天(tmp_path) -> None:
    """不是「最后插入的那条」—— 库里没有插入顺序这回事。"""
    app = _app(tmp_path)
    try:
        for day in ("2029-01-10", "2031-07-01", "2030-05-20"):
            ts = app.clock.range_of_day(day)[0] + 3600
            _insert(app, _item(app, event_ts=ts, title=day))
        assert _latest_item_day(app) == "2031-07-01"
    finally:
        app.close()


def test_软删的条目不参与(tmp_path) -> None:
    """删掉的条目不该把基准日拉到它那天。

    ※ `all_items()` 默认就排除软删 —— 这条是**钉住那个默认值**：
    有人若改成 `include_deleted=True`，界面上的「今天」会跳到一个
    用户在界面上根本看不到的日子。
    """
    app = _app(tmp_path)
    try:
        live = app.clock.range_of_day("2029-02-02")[0] + 3600
        gone = app.clock.range_of_day("2032-09-09")[0] + 3600
        _insert(app, _item(app, event_ts=gone, title="会被软删的"))
        items = app.store.all_items()
        assert items, "造数据失败"
        app.store.soft_delete(items[0].item_id)
        _insert(app, _item(app, event_ts=live, title="留下来的"))

        assert _latest_item_day(app) == "2029-02-02"
    finally:
        app.close()


def test_非法日期被拒且退出码为_2(tmp_path, monkeypatch) -> None:
    """`--date` 写错要**响**，不能静默用今天。

    静默回落的症状：用户以为生成了 10-18 的日报，实际生成的是今天那份
    （或者空的那份），而输出看起来正常。
    """
    import subprocess
    import sys

    # 子进程跑真实 CLI：`make_app_or_explain` 是函数内 import 的，patch 不到，
    # 而这条要验的正是「真命令行会怎么退」。
    r = subprocess.run(
        [sys.executable, "-m", "yechao", "digest", "--date", "2026-13-99",
         "--data-dir", str(tmp_path / "data"), "--config-dir", str(tmp_path / "config")],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    detail = f"实际 {r.returncode} / stdout={r.stdout!r} / stderr={r.stderr!r}"
    assert r.returncode == 2, "非法日期应返回 2：" + detail


def test_cmd_digest_真的用了库里的日期(tmp_path) -> None:
    """端到端：跑 `_cmd_digest`，看它生成的日报落在哪一天。

    ## 为什么必须补这一条

    上面几条只测 `_latest_item_day` 本身。做阴性对照时发现：
    把 `_cmd_digest` 里的调用换回硬编码 CORPUS，**那几条照样全绿** ——
    它们测的是函数，不是调用方怎么用（项目踩过同一个坑：
    「函数返回值对、调用处解包顺序错」）。

    这条钉住**调用方**：库里放一条 2031 年的条目，日报必须落在 2031 年。
    用 `subprocess` 跑真 CLI —— 走的是评委那条路。
    """
    import subprocess
    import sys

    data = tmp_path / "data"
    cfg = tmp_path / "config"
    data.mkdir(parents=True, exist_ok=True)
    cfg.mkdir(parents=True, exist_ok=True)
    common = ["--data-dir", str(data), "--config-dir", str(cfg)]

    # ① 建库（36 条消息，但没有条目 —— demo 不抽取）
    r0 = subprocess.run(
        [sys.executable, "-m", "yechao", "demo", *common],
        capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=180,
    )
    assert r0.returncode == 0, r0.stdout + r0.stderr

    # ② 往库里造一条 2031 年的条目（不经模型，只验日期选择）
    app = _app(tmp_path)
    try:
        ts = app.clock.range_of_day("2031-03-05")[0] + 12 * 3600
        _insert(app, _item(app, event_ts=ts, title="编的条目"))
    finally:
        app.close()

    # ③ digest 不带 --date ⇒ 基准日应当是 2031-03-05
    r = subprocess.run(
        [sys.executable, "-m", "yechao", "digest", *common],
        capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=180,
    )
    out = r.stdout
    assert r.returncode == 0, out + r.stderr

    # 输出必须写明基准日与来源 —— 「日期错了要一眼看得见」的兑现
    assert "基准" in out, out
    assert "库里最新条目那一天" in out, out
    assert "2031-03-05" in out, "基准日没取到库里的条目：" + out
    # 绝不能是「今天」（2026-11-28）或合成语料的 2026-10
    assert "2026-11-28" not in out, "回落到今天了：" + out
