"""信号归因：强度表、曝光不计分、匿名保护。"""

from __future__ import annotations

from yechao.domain.preference import signals as sig
from yechao.domain.preference import vocab

NOW = 1_800_000_000


def _item(**over):
    class Item:
        item_id = 1
        kind = "todo"
        group_id = 7
        actor_account = 101
        detail = "详情"
        links = ("https://example.test",)
        amount = None
        place = "图书馆"
        start_ts = None
        event_ts = NOW - 100

    for key, value in over.items():
        setattr(Item, key, value)
    return Item()


def _signal(kind, **over):
    base = dict(
        signal_id="s-1",
        client_event_id="c-1",
        item_id=1,
        signal_type=kind,
        occurred_at=NOW,
        surface="recommend",
    )
    base.update(over)
    return sig.Signal(**base)


def test_强度表逐行() -> None:
    assert vocab.SIGNAL_WEIGHTS[vocab.SignalType.EXPAND.value] == 0.5
    assert vocab.SIGNAL_WEIGHTS[vocab.SignalType.INTERESTED.value] == 3.0
    assert vocab.SIGNAL_WEIGHTS[vocab.SignalType.NOT_INTERESTED.value] == -3.0
    assert vocab.SIGNAL_WEIGHTS[vocab.SignalType.DELETE.value] == -3.0
    assert vocab.SIGNAL_WEIGHTS[vocab.SignalType.SKIP.value] == -1.0
    assert vocab.SIGNAL_WEIGHTS[vocab.SignalType.EXPOSURE.value] == 0.0


def test_曝光不产生维度证据() -> None:
    assert (
        sig.derive_evidence(_signal("exposure"), item=_item(), now=NOW, window_days=14)
        == []
    )


def test_停留不足五秒不上报() -> None:
    assert (
        sig.derive_evidence(
            _signal("dwell", duration_ms=4999), item=_item(), now=NOW, window_days=14
        )
        == []
    )


def test_匿名条目不写发送者维度() -> None:
    evidence = sig.derive_evidence(
        _signal("interested"), item=_item(actor_account=None), now=NOW, window_days=14
    )
    assert all(e.dimension_type != vocab.DimensionType.ACTOR.value for e in evidence)


def test_改类目双向生效() -> None:
    evidence = sig.derive_evidence(
        _signal("kind_change", old_kind="todo", new_kind="know"),
        item=_item(),
        now=NOW,
        window_days=14,
    )
    weights = {e.dimension_key: e.weight for e in evidence}
    assert weights["todo"] == -2.0
    assert weights["know"] == 2.0


def test_多来源均分权重() -> None:
    evidence = sig.derive_evidence(
        _signal("interested"),
        item=_item(),
        sources=[{"source": "qq"}, {"source": "mail"}],
        now=NOW,
        window_days=14,
    )
    source_weights = [
        e.weight
        for e in evidence
        if e.dimension_type == vocab.DimensionType.SOURCE.value
    ]
    assert source_weights == [1.5, 1.5]


def test_撤销抵消原证据() -> None:
    evidence = sig.derive_evidence(
        _signal("interested"), item=_item(), now=NOW, window_days=14
    )
    negated = sig.negate(evidence)
    assert sum(e.weight for e in negated) == -sum(e.weight for e in evidence)
