"""偏好仓储 —— SQLite 与 MySQL 共用一套读写逻辑。

※ 信号、证据、维度累计、条目状态与画像版本必须在**一个事务**里提交；
`record_signal` / `revoke_signal` 把这几件事收在每次调用中，用例层不需要
也不允许自己拼连接。
"""

from __future__ import annotations

import json
import math
import threading
from contextlib import contextmanager
from typing import Any

from yechao.domain.errors import ReadOnlyViolation, StorageError

_SIGNAL_COLS = (
    "signal_id, client_event_id, item_id, signal_type, occurred_at, "
    "source_surface, reason_code, old_kind, new_kind, duration_ms, "
    "revocable, revoked, revoked_at, item_invalidated"
)
_DIM_COLS = (
    "profile_version, dimension_type, dimension_key, label, band, confidence, "
    "learning_count, explicit_count, learning_mass, explicit_mass, score, "
    "last_evidence_at, manual_override"
)
_STATE_COLS = (
    "dimension_type, dimension_key, score, last_decay_at, learning_count, "
    "explicit_count, learning_mass, explicit_mass, last_evidence_at"
)
_ITEM_STATE_COLS = (
    "item_id, read_at, read_surface, snoozed_until, blocked_until, "
    "block_reason, updated_at"
)


def _get(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _finite(value: Any, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise StorageError(f"{name} 不是数字：{value!r}") from None
    if not math.isfinite(number):
        raise StorageError(f"{name} 不能是 NaN 或 Inf：{value!r}")
    return number


def _row_dict(row: Any, names: tuple[str, ...]) -> dict:
    return {name.strip(): row[name.strip()] for name in names}


class _PreferenceStoreBase:
    backend_name_value = "?"
    placeholder = "?"

    def __init__(self, factory: Any, *, readonly: bool = False) -> None:
        self._factory = factory
        self._readonly = readonly
        self._local = threading.local()

    @property
    def conn(self) -> Any:
        cur = getattr(self._local, "conn", None)
        if cur is None:
            cur = self._factory()
            self._local.conn = cur
        return cur

    def backend_name(self) -> str:
        return self.backend_name_value

    def _sql(self, text: str) -> str:
        return text if self.placeholder == "?" else text.replace("?", self.placeholder)

    @contextmanager
    def _tx(self):
        if self._readonly:
            raise ReadOnlyViolation("偏好仓储是只读打开的，写操作被拒绝")
        try:
            yield self.conn
            self.conn.commit()
        except Exception:
            try:
                self.conn.rollback()
            except Exception:
                pass
            raise

    def _upsert(
        self,
        table: str,
        columns: tuple[str, ...],
        pk: tuple[str, ...],
        values: tuple[Any, ...],
    ) -> tuple[str, tuple[Any, ...]]:
        fields = ", ".join(columns)
        slots = ", ".join(self.placeholder for _ in columns)
        updates = (
            ", ".join(f"{c} = excluded.{c}" for c in columns if c not in pk)
            if self.backend_name_value == "sqlite"
            else ", ".join(f"{c} = VALUES({c})" for c in columns if c not in pk)
        )
        if self.backend_name_value == "sqlite":
            return (
                f"INSERT INTO {table} ({fields}) VALUES ({slots}) "
                f"ON CONFLICT({', '.join(pk)}) DO UPDATE SET {updates}",
                values,
            )
        return (
            f"INSERT INTO {table} ({fields}) VALUES ({slots}) "
            f"ON DUPLICATE KEY UPDATE {updates}",
            values,
        )

    # ── 读 ──────────────────────────────────────────────────────

    def signal_by_client_event_id(self, client_event_id: str) -> dict | None:
        row = self.conn.execute(
            self._sql(
                f"SELECT {_SIGNAL_COLS} FROM preference_signals "
                "WHERE client_event_id = ?"
            ),
            (client_event_id,),
        ).fetchone()
        return _row_dict(row, tuple(_SIGNAL_COLS.split(","))) if row else None

    def recent_signal(
        self, item_id: int, signal_type: str, *, since: int
    ) -> dict | None:
        row = self.conn.execute(
            self._sql(
                f"SELECT {_SIGNAL_COLS} FROM preference_signals "
                "WHERE item_id = ? AND signal_type = ? AND occurred_at >= ? "
                "AND revoked = 0 ORDER BY occurred_at DESC LIMIT 1"
            ),
            (item_id, signal_type, since),
        ).fetchone()
        return _row_dict(row, tuple(_SIGNAL_COLS.split(","))) if row else None

    def signal_by_id(self, signal_id: str) -> dict | None:
        row = self.conn.execute(
            self._sql(
                f"SELECT {_SIGNAL_COLS} FROM preference_signals WHERE signal_id = ?"
            ),
            (str(signal_id),),
        ).fetchone()
        return _row_dict(row, tuple(_SIGNAL_COLS.split(","))) if row else None

    def signals_for_item(self, item_id: int) -> list[dict]:
        rows = self.conn.execute(
            self._sql(
                f"SELECT {_SIGNAL_COLS} FROM preference_signals "
                "WHERE item_id = ? ORDER BY occurred_at"
            ),
            (item_id,),
        ).fetchall()
        return [_row_dict(r, tuple(_SIGNAL_COLS.split(","))) for r in rows]

    def dimensions_of_signal(self, signal_id: str) -> list[dict]:
        rows = self.conn.execute(
            self._sql(
                "SELECT signal_id, dimension_type, dimension_key, occurred_at, "
                "weight, evidence_class FROM preference_signal_dimensions "
                "WHERE signal_id = ?"
            ),
            (signal_id,),
        ).fetchall()
        names = (
            "signal_id",
            "dimension_type",
            "dimension_key",
            "occurred_at",
            "weight",
            "evidence_class",
        )
        return [_row_dict(r, names) for r in rows]

    def dimension_state(self) -> list[dict]:
        rows = self.conn.execute(
            self._sql(
                f"SELECT {_STATE_COLS} FROM preference_dimension_state "
                "ORDER BY dimension_type, dimension_key"
            )
        ).fetchall()
        return [_row_dict(r, tuple(_STATE_COLS.split(","))) for r in rows]

    def active_profile(self) -> dict | None:
        row = self.conn.execute(
            self._sql(
                "SELECT profile_version, generated_at, status, signal_count, "
                "decay_half_life_days, used_model, model_endpoint_class, "
                "model_failure_code FROM preference_profiles "
                "WHERE is_active = 1 ORDER BY profile_version DESC LIMIT 1"
            )
        ).fetchone()
        names = (
            "profile_version",
            "generated_at",
            "status",
            "signal_count",
            "decay_half_life_days",
            "used_model",
            "model_endpoint_class",
            "model_failure_code",
        )
        return _row_dict(row, names) if row else None

    def profile_dimensions(self, version: int) -> list[dict]:
        rows = self.conn.execute(
            self._sql(
                f"SELECT {_DIM_COLS} FROM preference_dimensions "
                "WHERE profile_version = ? ORDER BY dimension_type, dimension_key"
            ),
            (version,),
        ).fetchall()
        return [_row_dict(r, tuple(_DIM_COLS.split(","))) for r in rows]

    def next_profile_version(self) -> int:
        row = self.conn.execute(
            self._sql(
                "SELECT COALESCE(MAX(profile_version), 0) + 1 FROM preference_profiles"
            )
        ).fetchone()
        return int(row[0])

    def item_states(self, item_ids: list[int]) -> dict[int, dict]:
        if not item_ids:
            return {}
        slots = ", ".join(self.placeholder for _ in item_ids)
        rows = self.conn.execute(
            self._sql(
                f"SELECT {_ITEM_STATE_COLS} FROM preference_item_state "
                f"WHERE item_id IN ({slots})"
            ),
            tuple(int(i) for i in item_ids),
        ).fetchall()
        out = {}
        for row in rows:
            data = _row_dict(row, tuple(_ITEM_STATE_COLS.split(",")))
            out[int(data["item_id"])] = data
        return out

    def overrides(self) -> list[dict]:
        rows = self.conn.execute(
            self._sql(
                "SELECT override_id, dimension_type, dimension_key, "
                "direction, set_at, expires_at, revoked "
                "FROM preference_overrides WHERE revoked = 0 "
                "ORDER BY override_id DESC"
            )
        ).fetchall()
        names = (
            "override_id",
            "dimension_type",
            "dimension_key",
            "direction",
            "set_at",
            "expires_at",
            "revoked",
        )
        return [_row_dict(r, names) for r in rows]

    def actions(self, *, limit: int = 20) -> list[dict]:
        rows = self.conn.execute(
            self._sql(
                "SELECT audit_id, at, action, result, detail_code "
                "FROM preference_actions ORDER BY at DESC LIMIT ?"
            ),
            (int(limit),),
        ).fetchall()
        names = ("audit_id", "at", "action", "result", "detail_code")
        return [_row_dict(r, names) for r in rows]

    def last_manual_refresh_at(self) -> int | None:
        row = self.conn.execute(
            self._sql(
                "SELECT MAX(generated_at) FROM preference_recommendation_runs "
                "WHERE manual_refresh = 1"
            )
        ).fetchone()
        value = row[0] if row else None
        return None if value is None else int(value)

    def last_recommendation_run(self) -> dict | None:
        row = self.conn.execute(
            self._sql(
                "SELECT run_id, generated_at, profile_version, candidate_total, "
                "candidate_considered, returned, degraded, degrade_code, "
                "empty_reason, duration_ms, manual_refresh, no_change, "
                "candidate_fingerprint FROM preference_recommendation_runs "
                "ORDER BY generated_at DESC LIMIT 1"
            )
        ).fetchone()
        names = (
            "run_id",
            "generated_at",
            "profile_version",
            "candidate_total",
            "candidate_considered",
            "returned",
            "degraded",
            "degrade_code",
            "empty_reason",
            "duration_ms",
            "manual_refresh",
            "no_change",
            "candidate_fingerprint",
        )
        return _row_dict(row, names) if row else None

    def recently_recommended_item_ids(self, *, since: int) -> set[int]:
        rows = self.conn.execute(
            self._sql(
                "SELECT DISTINCT item_id FROM preference_impressions "
                "WHERE shown_at >= ?"
            ),
            (since,),
        ).fetchall()
        return {int(r[0]) for r in rows}

    def digest_slot(self, digest_id: int) -> list[dict]:
        rows = self.conn.execute(
            self._sql(
                "SELECT digest_id, rank, item_id, reason_code, reason_text, overdue "
                "FROM digest_recommendations WHERE digest_id = ? ORDER BY rank"
            ),
            (digest_id,),
        ).fetchall()
        names = (
            "digest_id",
            "rank",
            "item_id",
            "reason_code",
            "reason_text",
            "overdue",
        )
        return [_row_dict(r, names) for r in rows]

    def signal_dimension_totals(self) -> list[dict]:
        rows = self.conn.execute(
            self._sql(
                "SELECT d.dimension_type, d.dimension_key, d.weight, d.evidence_class, "
                "d.occurred_at FROM preference_signal_dimensions d "
                "JOIN preference_signals s ON s.signal_id = d.signal_id "
                "WHERE s.revoked = 0 AND s.item_invalidated = 0 "
                "ORDER BY d.dimension_type, d.dimension_key, d.occurred_at"
            )
        ).fetchall()
        names = (
            "dimension_type",
            "dimension_key",
            "weight",
            "evidence_class",
            "occurred_at",
        )
        return [_row_dict(r, names) for r in rows]

    def recommendation_durations(self, *, since: int) -> list[int]:
        rows = self.conn.execute(
            self._sql(
                "SELECT duration_ms FROM preference_recommendation_runs "
                "WHERE generated_at >= ?"
            ),
            (int(since),),
        ).fetchall()
        return [int(r[0] or 0) for r in rows]

    def metrics_snapshot(self, *, since: int) -> dict[str, Any]:
        run_rows = self.conn.execute(
            self._sql(
                "SELECT COUNT(*), COALESCE(AVG(duration_ms), 0), "
                "COALESCE(MAX(duration_ms), 0), "
                "SUM(CASE WHEN degraded = 1 THEN 1 ELSE 0 END) "
                "FROM preference_recommendation_runs WHERE generated_at >= ?"
            ),
            (since,),
        ).fetchone()
        by_code = self.conn.execute(
            self._sql(
                "SELECT degrade_code, COUNT(*) FROM preference_recommendation_runs "
                "WHERE generated_at >= ? AND degraded = 1 GROUP BY degrade_code"
            ),
            (since,),
        ).fetchall()
        empty_rows = self.conn.execute(
            self._sql(
                "SELECT empty_reason, COUNT(*) FROM preference_recommendation_runs "
                "WHERE generated_at >= ? AND empty_reason IS NOT NULL "
                "GROUP BY empty_reason"
            ),
            (since,),
        ).fetchall()
        signals_total = int(
            self.conn.execute(
                self._sql("SELECT COUNT(*) FROM preference_signals")
            ).fetchone()[0]
        )
        signals_recent = int(
            self.conn.execute(
                self._sql(
                    "SELECT COUNT(*) FROM preference_signals WHERE occurred_at >= ?"
                ),
                (since,),
            ).fetchone()[0]
        )
        feedback_rows = self.conn.execute(
            self._sql(
                "SELECT signal_type, COUNT(*) FROM preference_signals "
                "WHERE signal_type IN ('interested', 'not_interested', 'later', 'read') "
                "AND revoked = 0 GROUP BY signal_type"
            )
        ).fetchall()
        impressions = int(
            self.conn.execute(
                self._sql(
                    "SELECT COUNT(*) FROM preference_impressions WHERE shown_at >= ?"
                ),
                (since,),
            ).fetchone()[0]
        )
        clicks = int(
            self.conn.execute(
                self._sql(
                    "SELECT COUNT(*) FROM preference_impressions "
                    "WHERE shown_at >= ? AND clicked = 1"
                ),
                (since,),
            ).fetchone()[0]
        )
        return {
            "runs": int(run_rows[0] or 0),
            "duration_avg": float(run_rows[1] or 0),
            "duration_max": int(run_rows[2] or 0),
            "degraded_count": int(run_rows[3] or 0),
            "degraded_by_code": {str(k): int(v) for k, v in by_code},
            "empty_by_reason": {str(k): int(v) for k, v in empty_rows},
            "signals_total": signals_total,
            "signals_recent": signals_recent,
            "feedback": {str(k): int(v) for k, v in feedback_rows},
            "impressions": impressions,
            "clicks": clicks,
        }

    # ── 写 ──────────────────────────────────────────────────────

    def record_signal(
        self,
        signal: Any,
        dimensions: list[Any],
        states: list[Any],
        profile: Any | None,
        profile_dimensions: list[Any],
        item_state: Any,
    ) -> dict:
        signal_id = str(_get(signal, "signal_id"))
        with self._tx():
            self.conn.execute(
                self._sql(
                    f"INSERT INTO preference_signals ({_SIGNAL_COLS}) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                ),
                (
                    signal_id,
                    str(_get(signal, "client_event_id")),
                    int(_get(signal, "item_id")),
                    str(_get(signal, "signal_type")),
                    int(_get(signal, "occurred_at")),
                    str(_get(signal, "surface", "recommend")),
                    _get(signal, "reason_code"),
                    _get(signal, "old_kind"),
                    _get(signal, "new_kind"),
                    int(_get(signal, "duration_ms", 0) or 0),
                    1 if _get(signal, "revocable", True) else 0,
                    1 if _get(signal, "revoked", False) else 0,
                    _get(signal, "revoked_at"),
                    1 if _get(signal, "item_invalidated", False) else 0,
                ),
            )
            for evidence in dimensions:
                dtype = str(_get(evidence, "dimension_type"))
                key = str(_get(evidence, "dimension_key"))
                self.conn.execute(
                    self._sql(
                        "INSERT INTO preference_signal_dimensions "
                        "(signal_id, dimension_type, dimension_key, occurred_at, weight, evidence_class) "
                        "VALUES (?, ?, ?, ?, ?, ?)"
                    ),
                    (
                        signal_id,
                        dtype,
                        key,
                        int(_get(signal, "occurred_at")),
                        _finite(_get(evidence, "weight"), "weight"),
                        str(_get(evidence, "evidence_class")),
                    ),
                )
            self._write_states(states)
            if profile is not None:
                self._write_profile(profile, profile_dimensions)
            if item_state is not None:
                self._write_item_state(item_state)
        return {"signal_id": signal_id}

    def revoke_signal(
        self,
        signal_id: str,
        *,
        now: int,
        states: list[Any],
        profile: Any,
        profile_dimensions: list[Any],
        item_state: Any,
    ) -> bool:
        with self._tx():
            cur = self.conn.execute(
                self._sql(
                    "UPDATE preference_signals SET revoked = 1, revoked_at = ? "
                    "WHERE signal_id = ? AND revoked = 0"
                ),
                (int(now), str(signal_id)),
            )
            if int(getattr(cur, "rowcount", 0) or 0) == 0:
                return False
            self._write_states(states)
            self._write_profile(profile, profile_dimensions)
            self._write_item_state(item_state)
        return True

    def _write_states(self, states: list[Any]) -> None:
        for state in states or ():
            self.conn.execute(
                *self._upsert(
                    "preference_dimension_state",
                    _STATE_COLS.split(", "),
                    ("dimension_type", "dimension_key"),
                    (
                        str(_get(state, "dimension_type")),
                        str(_get(state, "dimension_key")),
                        _finite(_get(state, "score", 0), "score"),
                        int(_get(state, "last_decay_at", 0) or 0),
                        int(_get(state, "learning_count", 0) or 0),
                        int(_get(state, "explicit_count", 0) or 0),
                        _finite(_get(state, "learning_mass", 0), "learning_mass"),
                        _finite(_get(state, "explicit_mass", 0), "explicit_mass"),
                        int(_get(state, "last_evidence_at", 0) or 0),
                    ),
                )
            )

    def _write_profile(self, profile: Any, dimensions: list[Any]) -> None:
        version = int(_get(profile, "profile_version"))
        self.conn.execute(
            *self._upsert(
                "preference_profiles",
                (
                    "profile_version",
                    "generated_at",
                    "status",
                    "signal_count",
                    "decay_half_life_days",
                    "used_model",
                    "model_endpoint_class",
                    "model_failure_code",
                    "is_active",
                ),
                ("profile_version",),
                (
                    version,
                    int(_get(profile, "generated_at")),
                    str(_get(profile, "status", "cold_start")),
                    int(_get(profile, "signal_count", 0) or 0),
                    int(_get(profile, "decay_half_life_days", 30) or 30),
                    1 if _get(profile, "used_model", False) else 0,
                    _get(profile, "model_endpoint_class"),
                    _get(profile, "model_failure_code"),
                    0,
                ),
            )
        )
        self.conn.execute(
            self._sql(
                "UPDATE preference_profiles SET is_active = 0 "
                "WHERE is_active = 1 AND profile_version <> ?"
            ),
            (version,),
        )
        self.conn.execute(
            self._sql(
                "UPDATE preference_profiles SET is_active = 1 WHERE profile_version = ?"
            ),
            (version,),
        )
        self.conn.execute(
            self._sql("DELETE FROM preference_dimensions WHERE profile_version = ?"),
            (version,),
        )
        for row in dimensions or ():
            self.conn.execute(
                self._sql(
                    f"INSERT INTO preference_dimensions ({_DIM_COLS}) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                ),
                (
                    version,
                    str(_get(row, "dimension_type")),
                    str(_get(row, "dimension_key", "")),
                    str(_get(row, "label", "")),
                    str(_get(row, "band", "neutral")),
                    str(_get(row, "confidence", "low")),
                    int(_get(row, "learning_count", 0) or 0),
                    int(_get(row, "explicit_count", 0) or 0),
                    _finite(_get(row, "learning_mass", 0), "learning_mass"),
                    _finite(_get(row, "explicit_mass", 0), "explicit_mass"),
                    _finite(_get(row, "score", 0), "score"),
                    int(_get(row, "last_evidence_at", 0) or 0),
                    _get(row, "manual_override"),
                ),
            )
        # 只保留最近 5 个版本，且绝不删当前活跃版本。
        keep = int(
            self.conn.execute(
                self._sql("SELECT COUNT(*) FROM preference_profiles")
            ).fetchone()[0]
        )
        if keep > 5:
            rows = self.conn.execute(
                self._sql(
                    "SELECT profile_version FROM preference_profiles "
                    "WHERE is_active = 0 ORDER BY profile_version ASC LIMIT ?"
                ),
                (keep - 5,),
            ).fetchall()
            for row in rows:
                self.conn.execute(
                    self._sql(
                        "DELETE FROM preference_dimensions WHERE profile_version = ?"
                    ),
                    (int(row[0]),),
                )
                self.conn.execute(
                    self._sql(
                        "DELETE FROM preference_profiles WHERE profile_version = ?"
                    ),
                    (int(row[0]),),
                )

    def _write_item_state(self, item_state: Any) -> None:
        self.conn.execute(
            *self._upsert(
                "preference_item_state",
                _ITEM_STATE_COLS.split(", "),
                ("item_id",),
                (
                    int(_get(item_state, "item_id")),
                    _get(item_state, "read_at"),
                    _get(item_state, "read_surface"),
                    _get(item_state, "snoozed_until"),
                    _get(item_state, "blocked_until"),
                    _get(item_state, "block_reason"),
                    int(_get(item_state, "updated_at", 0) or 0),
                ),
            )
        )

    def set_override(self, override: Any) -> None:
        with self._tx():
            self.conn.execute(
                self._sql(
                    "INSERT INTO preference_overrides "
                    "(dimension_type, dimension_key, direction, set_at, expires_at, revoked) "
                    "VALUES (?, ?, ?, ?, ?, 0)"
                ),
                (
                    str(_get(override, "dimension_type")),
                    str(_get(override, "dimension_key")),
                    str(_get(override, "direction")),
                    int(_get(override, "set_at")),
                    _get(override, "expires_at"),
                ),
            )

    def revoke_override(self, override_id: int, *, now: int) -> bool:
        with self._tx():
            cur = self.conn.execute(
                self._sql(
                    "UPDATE preference_overrides SET revoked = 1, expires_at = ? "
                    "WHERE override_id = ? AND revoked = 0"
                ),
                (int(now), int(override_id)),
            )
            return int(getattr(cur, "rowcount", 0) or 0) > 0

    def append_action(
        self, action: str, *, at: int, result: str, detail_code: str = ""
    ) -> None:
        with self._tx():
            self.conn.execute(
                self._sql(
                    "INSERT INTO preference_actions (at, action, result, detail_code) "
                    "VALUES (?, ?, ?, ?)"
                ),
                (int(at), str(action), str(result), str(detail_code)),
            )

    def record_recommendation(
        self, run: Any, items: list[Any], impressions: list[Any]
    ) -> None:
        with self._tx():
            self.conn.execute(
                self._sql(
                    "INSERT INTO preference_recommendation_runs "
                    "(run_id, generated_at, profile_version, candidate_total, "
                    "candidate_considered, returned, degraded, degrade_code, "
                    "empty_reason, duration_ms, manual_refresh, no_change, "
                    "filter_counts, candidate_fingerprint) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                ),
                (
                    str(_get(run, "run_id")),
                    int(_get(run, "generated_at")),
                    _get(run, "profile_version"),
                    int(_get(run, "candidate_total", 0) or 0),
                    int(_get(run, "candidate_considered", 0) or 0),
                    int(_get(run, "returned", 0) or 0),
                    1 if _get(run, "degraded", False) else 0,
                    _get(run, "degrade_code"),
                    _get(run, "empty_reason"),
                    int(_get(run, "duration_ms", 0) or 0),
                    1 if _get(run, "manual_refresh", False) else 0,
                    1 if _get(run, "no_change", False) else 0,
                    json.dumps(
                        _get(run, "filter_counts", {}) or {}, ensure_ascii=False
                    ),
                    str(_get(run, "candidate_fingerprint", "")),
                ),
            )
            for item in items or ():
                self.conn.execute(
                    self._sql(
                        "INSERT INTO preference_impressions "
                        "(item_id, rank, profile_version, shown_at, surface, clicked) "
                        "VALUES (?, ?, ?, ?, ?, 0)"
                    ),
                    (
                        int(_get(item, "item_id")),
                        int(_get(item, "rank")),
                        int(_get(run, "profile_version") or 0),
                        int(_get(run, "generated_at")),
                        str(_get(item, "surface", "recommend")),
                    ),
                )

    def replace_digest_slot(self, digest_id: int, slots: list[Any]) -> None:
        with self._tx():
            self.conn.execute(
                self._sql("DELETE FROM digest_recommendations WHERE digest_id = ?"),
                (int(digest_id),),
            )
            for slot in slots or ():
                self.conn.execute(
                    self._sql(
                        "INSERT INTO digest_recommendations "
                        "(digest_id, rank, item_id, reason_code, reason_text, overdue) "
                        "VALUES (?, ?, ?, ?, ?, ?)"
                    ),
                    (
                        int(digest_id),
                        int(_get(slot, "rank")),
                        int(_get(slot, "item_id")),
                        str(_get(slot, "reason_code", "generic_time")),
                        str(_get(slot, "reason_text", ""))[:255],
                        1 if _get(slot, "overdue", False) else 0,
                    ),
                )

    def replace_profile(self, profile: Any, dimensions: list[Any] | None = None) -> int:
        with self._tx():
            self._write_profile(
                profile,
                dimensions
                if dimensions is not None
                else (_get(profile, "dimensions", []) or []),
            )
        return int(_get(profile, "profile_version", 0) or 0)

    def clear_all(self) -> dict[str, int]:
        tables = (
            "preference_signals",
            "preference_signal_dimensions",
            "preference_profiles",
            "preference_dimensions",
            "preference_dimension_state",
            "preference_item_state",
            "preference_overrides",
            "preference_recommendation_runs",
            "preference_impressions",
        )
        removed: dict[str, int] = {}
        with self._tx():
            for table in tables:
                count = int(
                    self.conn.execute(
                        self._sql(f"SELECT COUNT(*) FROM {table}")
                    ).fetchone()[0]
                )
                removed[table] = count
                self.conn.execute(self._sql(f"DELETE FROM {table}"))
        removed["digest_recommendations"] = 0
        return removed


class SqlitePreferenceStore(_PreferenceStoreBase):
    backend_name_value = "sqlite"
    placeholder = "?"


class MySqlPreferenceStore(_PreferenceStoreBase):
    backend_name_value = "mysql"
    placeholder = "%s"


class SqlitePreferenceCatalog:
    """候选条目：复用 SqliteStore.window_items，避免跨库 join。"""

    def __init__(self, items: Any) -> None:
        self.items = items

    def candidates(self, *, since: int, until: int, limit: int) -> list[Any]:
        rows = self.items.window_items(since=since, until=until)
        return rows[: max(0, int(limit))]

    def candidate_count(self, *, since: int, until: int) -> int:
        return len(self.items.window_items(since=since, until=until))

    def sources_by_item(self, item_ids: list[int]) -> dict[int, tuple[str, ...]]:
        """批量取来源 slug，禁止评分时为每条条目单独查一次。"""
        out: dict[int, set[str]] = {}
        ids = [int(i) for i in item_ids]
        for start in range(0, len(ids), 500):
            chunk = ids[start : start + 500]
            slots = ", ".join("?" for _ in chunk)
            rows = self.items.conn.execute(
                f"SELECT s.item_id, m.source FROM item_sources s "
                f"JOIN messages m ON m.msg_id = s.msg_id "
                f"WHERE s.item_id IN ({slots})",
                tuple(chunk),
            ).fetchall()
            for row in rows:
                if row[1]:
                    out.setdefault(int(row[0]), set()).add(str(row[1]))
        return {i: tuple(sorted(v)) for i, v in out.items()}


class MySqlPreferenceCatalog(SqlitePreferenceCatalog):
    """MySQL 那边的形状与 SQLite 逐字一致。"""

    def sources_by_item(self, item_ids: list[int]) -> dict[int, tuple[str, ...]]:
        out: dict[int, set[str]] = {}
        ids = [int(i) for i in item_ids]
        for start in range(0, len(ids), 500):
            chunk = ids[start : start + 500]
            slots = ", ".join("%s" for _ in chunk)
            rows = self.items.conn.execute(
                f"SELECT s.item_id, m.source FROM item_sources s "
                f"JOIN messages m ON m.msg_id = s.msg_id "
                f"WHERE s.item_id IN ({slots})",
                tuple(chunk),
            ).fetchall()
            for row in rows:
                if row[1]:
                    out.setdefault(int(row[0]), set()).add(str(row[1]))
        return {i: tuple(sorted(v)) for i, v in out.items()}


class KvPreferenceLock:
    """用 `kvs` 表达的画像分析锁（owner + 过期时间）。"""

    NAME = "preference_rebuild_lock"

    def __init__(self, kv: Any) -> None:
        self.kv = kv

    def acquire(self, name: str, owner: str, *, now: int, ttl: int) -> bool:
        raw = self.kv.get_kv(name)
        if raw:
            try:
                data = json.loads(raw)
            except ValueError:
                data = {}
            current = str(data.get("owner") or "")
            expires = int(data.get("expires_at") or 0)
            if current and expires > now and current != owner:
                return False
        self.kv.set_kv(
            name,
            json.dumps(
                {"owner": str(owner), "expires_at": int(now) + int(ttl)},
                ensure_ascii=False,
            ),
        )
        return True

    def release(self, name: str, owner: str) -> None:
        raw = self.kv.get_kv(name)
        if not raw:
            return
        try:
            data = json.loads(raw)
        except ValueError:
            data = {}
        if str(data.get("owner") or "") == str(owner):
            self.kv.set_kv(name, "")
