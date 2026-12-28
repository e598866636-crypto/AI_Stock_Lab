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
