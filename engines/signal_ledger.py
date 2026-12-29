"""engines/signal_ledger.py — 訊號追蹤帳本（v2.9.87）。

每日把訊號凍結存檔（同日同檔同訊號不覆寫，防事後改寫），
5/20 個交易日後以 stock_prices 收盤自動對帳，累積真實樣本外證據。
未滿天數保持 NULL（待對帳），不估計、不編造。
"""
import sqlite3
from datetime import datetime, timezone

from engines.config import resolve_db_path
from engines.logging_config import get_logger
logger = get_logger(__name__)


def freeze_signals(rows, signal_date, signal_name="trend_score", db_path=None) -> dict:
    """rows: iterable of dict(code, score, close_price)。回傳凍結/略過數。"""
    # v2.9.96 PIT：未來訊號日禁止凍結（防事後改寫）
    from engines.pit_discipline import validate_signal_timing
    _pit = validate_signal_timing(signal_date)
    if not _pit["ok"]:
        raise ValueError("；".join(_pit["problems"]))
    from engines.db_engine import DatabaseEngine
    conn = DatabaseEngine.get_connection(db_path)
    frozen = skipped = 0
    try:
        for r in rows:
            cur = conn.execute(
                "INSERT OR IGNORE INTO signal_ledger"
                "(signal_date,code,signal_name,score,close_price,frozen_at) VALUES(?,?,?,?,?,?)",
                (signal_date, str(r["code"]), signal_name, r.get("score"),
                 r.get("close_price"), datetime.now(timezone.utc).isoformat()))
            if cur.rowcount:
                frozen += 1
            else:
                skipped += 1
        conn.commit()
    finally:
        conn.close()
    return {"frozen": frozen, "skipped_existing": skipped, "signal_date": signal_date}


def reconcile(db_path=None) -> dict:
    """以 stock_prices 第 5/20 個後續交易日收盤對帳未完成列。"""
    from engines.db_engine import DatabaseEngine
    conn = DatabaseEngine.get_connection(db_path)
    updated = 0
    try:
        pending = conn.execute(
            "SELECT signal_date,code,signal_name,close_price,ret_5d,ret_20d "
            "FROM signal_ledger WHERE ret_20d IS NULL").fetchall()
        for sdate, code, name, close0, r5, r20 in pending:
            if not close0:
                continue
            future = [row[0] for row in conn.execute(
                "SELECT close FROM stock_prices WHERE ticker=? AND date>? "
                "ORDER BY date LIMIT 20", (code, sdate))]
            new5 = (future[4] / close0 - 1) if r5 is None and len(future) >= 5 else r5
            new20 = (future[19] / close0 - 1) if r20 is None and len(future) >= 20 else r20
            if new5 != r5 or new20 != r20:
                conn.execute(
                    "UPDATE signal_ledger SET ret_5d=?,ret_20d=?,reconciled_at=? "
                    "WHERE signal_date=? AND code=? AND signal_name=?",
                    (new5, new20, datetime.now(timezone.utc).isoformat(), sdate, code, name))
                updated += 1
        conn.commit()
        total, done5, done20 = conn.execute(
            "SELECT COUNT(*),COUNT(ret_5d),COUNT(ret_20d) FROM signal_ledger").fetchone()
    finally:
        conn.close()
    return {"updated": updated, "total": total, "reconciled_5d": done5, "reconciled_20d": done20}


def load_ledger(limit=200, db_path=None):
    """讀回凍結訊號（新到舊）；表不存在/空回空 list，不編造。"""
    from engines.db_engine import DatabaseEngine
    conn = DatabaseEngine.get_connection(db_path)
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(signal_ledger)")]
        if not cols:
            return []
        cur = conn.execute(
            "SELECT signal_date,code,signal_name,score,close_price,ret_5d,ret_20d "
            "FROM signal_ledger ORDER BY signal_date DESC,code LIMIT ?", (int(limit),))
        keys = ["signal_date", "code", "signal_name", "score",
                "close_price", "ret_5d", "ret_20d"]
        return [dict(zip(keys, row)) for row in cur.fetchall()]
    finally:
        conn.close()


def ledger_summary(rows=None, db_path=None) -> dict:
    """帳本彙總：總數、已對帳數、5/20日平均報酬與勝率（樣本不足明示）。"""
    if rows is None:
        rows = load_ledger(limit=100000, db_path=db_path)
    def _stats(key):
        vals = [float(r[key]) for r in rows if r.get(key) is not None]
        if not vals:
            return {"n": 0, "avg_ret_pct": None, "win_rate_pct": None}
        return {"n": len(vals),
                "avg_ret_pct": round(sum(vals) / len(vals) * 100, 2),
                "win_rate_pct": round(sum(1 for v in vals if v > 0) / len(vals) * 100, 1)}
    dates = sorted({str(r.get("signal_date")) for r in rows if r.get("signal_date")})
    return {"total": len(rows), "signal_days": len(dates),
            "latest_signal_date": dates[-1] if dates else None,
            "ret_5d": _stats("ret_5d"), "ret_20d": _stats("ret_20d"),
            "label": ("樣本不足（已對帳 <30 筆），僅累積證據、不作勝率結論"
                      if _stats("ret_20d")["n"] < 30 else "已對帳 ≥30 筆，可初步判讀")}

LOGIC_VERSION = 96
DAILY_SIGNAL_NAME = "trend_strong_70"


def freeze_daily_trend_signals(expected_date, db_path=None, scan=None) -> dict:
    """每日自動凍結（v2.9.94，XQ 策略生命週期閉環概念原創實作）：
    應有收盤日當天趨勢強度≥70 且 60 日正報酬（條件交集多方定義）的
    股票凍結進帳本並對帳舊訊號。同日已凍結直接略過（不重掃、不覆寫）；
    榜列日期非應有收盤日者不凍結，不把舊榜冒充今日訊號。"""
    from engines.db_engine import DatabaseEngine
    expected_date = str(expected_date)[:10]
    conn = DatabaseEngine.get_connection(db_path)
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS signal_ledger ("
            "signal_date TEXT NOT NULL, code TEXT NOT NULL,"
            "signal_name TEXT NOT NULL, score REAL, close_price REAL,"
            "frozen_at TEXT NOT NULL, ret_5d REAL, ret_20d REAL,"
            "reconciled_at TEXT,"
            "PRIMARY KEY (signal_date, code, signal_name))")
        existing = conn.execute(
            "SELECT COUNT(*) FROM signal_ledger WHERE signal_date=? AND signal_name=?",
            (expected_date, DAILY_SIGNAL_NAME)).fetchone()[0]
        conn.commit()
    finally:
        conn.close()
    if existing:
        rec = reconcile(db_path=db_path)
        return {"status": "already_frozen", "signal_date": expected_date,
                "existing": int(existing), "frozen": 0, "reconcile": rec}
    if scan is None:
        from engines.trend_signals import scan_cached_strength
        scan = scan_cached_strength(db_path=db_path)
    rows = []
    if scan is not None and not getattr(scan, "empty", True):
        for _, r in scan.iterrows():
            if (str(r.get("日期"))[:10] == expected_date
                    and float(r.get("trend_score") or 0) >= 70
                    and float(r.get("60日漲幅%") or 0) > 0):
                rows.append({"code": str(r["代號"]),
                             "score": float(r["trend_score"]),
                             "close_price": float(r["收盤"])})
    if not rows:
        return {"status": "no_current_signals", "signal_date": expected_date,
                "frozen": 0, "existing": 0,
                "message": "榜單無應有收盤日當天的多方交集訊號，未凍結（不以舊榜冒充）"}
    res = freeze_signals(rows, expected_date,
                         signal_name=DAILY_SIGNAL_NAME, db_path=db_path)
    rec = reconcile(db_path=db_path)
    return {"status": "frozen", "signal_date": expected_date,
            "frozen": res["frozen"], "skipped_existing": res["skipped_existing"],
            "reconcile": rec}
