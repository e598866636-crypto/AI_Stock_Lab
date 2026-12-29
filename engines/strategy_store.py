"""engines/strategy_store.py — 選股策略保存與名單 diff（v2.9.96）。

概念吸收自 XQ/WantGoo 公開「選股策略保存」功能使用方式，原創實作：
保存策略名稱＋篩選參數＋當次名單＋執行日（run_date），之後重跑可與
保存名單做 diff（新增/移除/續留），看名單變化而非只看當下。
PIT：run_date 不得為未來日（pit_discipline.validate_signal_timing）；
同名策略再次保存＝更新為最新一次（保留 created_at，updated_at 更新），
歷史名單不另存版本——diff 對象是「上次保存」vs「本次結果」，明示口徑。
雲端檔案系統不持久，保存可能隨重啟清空，UI 明示。
"""
import json
import sqlite3
from datetime import datetime, timezone

LOGIC_VERSION = 96

_SCHEMA = """
CREATE TABLE IF NOT EXISTS saved_screen_strategies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    params_json TEXT NOT NULL DEFAULT '{}',
    tickers_json TEXT NOT NULL DEFAULT '[]',
    run_date TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
)"""


def _conn(db_path=None):
    from engines.db_engine import DatabaseEngine
    conn = DatabaseEngine.get_connection(db_path)
    conn.execute(_SCHEMA)
    return conn


def _norm_tickers(tickers):
    seen, out = set(), []
    for t in tickers or []:
        code = str(t).strip()
        if code and code not in seen:
            seen.add(code)
            out.append(code)
    return out


def save_strategy(name, params, tickers, run_date, db_path=None) -> dict:
    name = str(name or "").strip()
    if not name:
        raise ValueError("策略名稱不可空白")
    from engines.pit_discipline import validate_signal_timing
    check = validate_signal_timing(run_date)
    if not check["ok"]:
        raise ValueError("；".join(check["problems"]))
    codes = _norm_tickers(tickers)
    now = datetime.now(timezone.utc).isoformat()
    conn = _conn(db_path)
    try:
        conn.execute(
            "INSERT INTO saved_screen_strategies"
            "(name,params_json,tickers_json,run_date,created_at,updated_at)"
            " VALUES(?,?,?,?,?,?)"
            " ON CONFLICT(name) DO UPDATE SET params_json=excluded.params_json,"
            " tickers_json=excluded.tickers_json, run_date=excluded.run_date,"
            " updated_at=excluded.updated_at",
            (name, json.dumps(params or {}, ensure_ascii=False, default=str),
             json.dumps(codes, ensure_ascii=False), str(run_date)[:10], now, now))
        conn.commit()
    finally:
        conn.close()
    return {"name": name, "run_date": str(run_date)[:10], "count": len(codes)}


def list_strategies(db_path=None) -> list:
    conn = _conn(db_path)
    try:
        rows = conn.execute(
            "SELECT name,params_json,tickers_json,run_date,created_at,updated_at"
            " FROM saved_screen_strategies ORDER BY updated_at DESC").fetchall()
    finally:
        conn.close()
    out = []
    for name, params, tickers, run_date, created, updated in rows:
        try:
            codes = json.loads(tickers)
        except (ValueError, TypeError):
            codes = []
        try:
            p = json.loads(params)
        except (ValueError, TypeError):
            p = {}
        out.append({"name": name, "params": p, "tickers": codes,
                    "count": len(codes), "run_date": run_date,
                    "created_at": created, "updated_at": updated})
    return out


def delete_strategy(name, db_path=None) -> bool:
    conn = _conn(db_path)
    try:
        cur = conn.execute(
            "DELETE FROM saved_screen_strategies WHERE name=?", (str(name),))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def diff_tickers(saved, current) -> dict:
    """名單 diff：新增（本次有、上次無）/移除/續留，保留原順序。"""
    old, new = _norm_tickers(saved), _norm_tickers(current)
    old_set, new_set = set(old), set(new)
    added = [c for c in new if c not in old_set]
    removed = [c for c in old if c not in new_set]
    kept = [c for c in new if c in old_set]
    return {"added": added, "removed": removed, "kept": kept,
            "added_count": len(added), "removed_count": len(removed),
            "kept_count": len(kept),
            "turnover_pct": (round((len(added) + len(removed)) /
                                   max(len(old) + len(new), 1) * 100, 1))}
