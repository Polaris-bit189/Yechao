"""点评分与排序：过滤、强负向否决、确定性、保质期标记。"""

from __future__ import annotations

from yechao.domain.preference import rank as rank_mod
from yechao.domain.preference import vocab

NOW = 1_800_000_000


def _cand(i, *, kind="todo", group=1, event=None, deadline=None, account=101):
    return rank_mod.Candidate(
        item_id=i,
        kind=kind,
        kind_label="要办的事",
        title=f"条目{i}",
        detail=None,
        event_ts=event if event is not None else NOW - 100,
        deadline_ts=deadline,
        group_id=group,
        group_name=f"群{group}",
        actor="某成员",
        actor_account=account,
        place=None,
        amount=None,
    )


def _stats(**over):
    base = {
        "dimension_type": "kind",
        "dimension_key": "todo",
        "label": "要办的事",
        "band": "strong_positive",
        "confidence": "high",
        "learning_count": 10,
        "explicit_count": 1,
        "learning_mass": 10.0,
        "explicit_mass": 3.0,
        "score": 8.0,
        "last_evidence_at": NOW - 100,
        "manual_override": None,
    }
    base.update(over)
    return {(base["dimension_type"], base["dimension_key"]): base}


def test_强正向排在前面() -> None:
    stats = _stats()
    group_row = dict(next(iter(stats.values())))
    group_row.update(
        dimension_type="group", dimension_key="g:1", label="群1", band="strong_positive"
    )
    stats[("group", "g:1")] = group_row
    strong = rank_mod.score_candidate(_cand(1), stats, now=NOW, window_days=14)
    neutral = rank_mod.score_candidate(_cand(2), {}, now=NOW, window_days=14)
    assert strong.match_band == vocab.MatchBand.STRONG.value
    assert neutral.match_band == vocab.MatchBand.NEUTRAL.value


def test_强负向一票否决() -> None:
    detail = rank_mod.score_candidate(
        _cand(1), _stats(band="strong_negative"), now=NOW, window_days=14
    )
    assert detail.veto is True


def test_已读与屏蔽被过滤() -> None:
    cands = [_cand(1), _cand(2)]
    states = {1: {"read_at": NOW}, 2: {"blocked_until": NOW + 60}}
    assert rank_mod.filter_candidates(cands, states, now=NOW) == []


def test_24小时去重() -> None:
    cands = [_cand(1), _cand(2)]
    out = rank_mod.filter_candidates(cands, {}, now=NOW, recently_recommended={1})
    assert [c.item_id for c in out] == [2]
    out2 = rank_mod.filter_candidates(
        cands, {}, now=NOW, recently_recommended={1}, skip_recent=True
    )
    assert [c.item_id for c in out2] == [1, 2]


def test_逾期标记保留截止时间() -> None:
    detail = rank_mod.score_candidate(
        _cand(1, deadline=NOW - 600), {}, now=NOW, window_days=14
    )
    assert detail.overdue is True
    assert detail.candidate.deadline_ts == NOW - 600


def test_排序确定性() -> None:
    cands = [_cand(i) for i in range(1, 8)]

    def run():
        scored = [
            rank_mod.score_candidate(c, _stats(), now=NOW, window_days=14)
            for c in cands
        ]
        scored.sort(
            key=lambda d: (
                rank_mod._BAND_ORDER[d.match_band],
                1 if d.overdue else 0,
                rank_mod.deadline_bucket(d.candidate, now=NOW),
                -d.candidate.event_ts,
                rank_mod.tie_hash(9, d.candidate.item_id, NOW),
            )
        )
        return [d.candidate.item_id for d in scored]

    assert run() == run()


def test_多样性连续不超过3条() -> None:
    cands = [_cand(i, group=1, kind="todo") for i in range(1, 7)]
    out, relaxed = rank_mod._diversify_band(
        [rank_mod.score_candidate(c, _stats(), now=NOW, window_days=14) for c in cands],
        9,
        NOW,
    )
    assert relaxed is True or len(out) <= 3


def test_探索位不越过强负向_组合层由用例守() -> None:
    # 这里只断言 rank 的评分层：强负向的探索候选仍会被 veto。
    detail = rank_mod.score_candidate(
        _cand(1), _stats(band="strong_negative"), now=NOW, window_days=14
    )
    assert detail.veto is True
