"""engines/legacy_cleanup.py — 舊資料列清理（v2.9.77）。

封裝 DB 歷史遺留問題列：未來日期、無效 OHLC、零/空成交量、
重複 (ticker,date)。預設 dry-run 只盤點不刪除；實際刪除須明確
--apply 且先備份（工具層處理）。零成交量列可能為停牌/無成交，
預設不刪，須 --include-zero-volume 明確納入。
"""
import sqlite3
from datetime import date

LOGIC_VERSION = 77

_CATEGORIES = {
    "future_date": "date > ?",
    "invalid_ohlc": "close IS NULL OR close <= 0 OR high IS NULL OR low IS NULL OR high < low",
    "zero_or_null_volume": "volume IS NULL OR volume = 0",
}


def scan_legacy_rows(db_path, today=None) -> dict:
    today = today or date.today().isoformat()
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        total = conn.execute("SELECT COUNT(*) FROM stock_prices").fetchone()[0]
        counts = {}
        for name, cond in _CATEGORIES.items():
            params = (today,) if name == "future_date" else ()
            counts[name] = conn.execute(
                f"SELECT COUNT(*) FROM stock_prices WHERE {cond}", params).fetchone()[0]
        counts["duplicate_ticker_date"] = conn.execute(
            "SELECT COALESCE(SUM(c-1),0) FROM (SELECT COUNT(*) c FROM stock_prices "
            "GROUP BY ticker, date HAVING c > 1)").fetchone()[0]
        sample = conn.execute(
            "SELECT ticker, date FROM stock_prices WHERE date > ? "
            "OR close IS NULL OR close <= 0 OR high < low LIMIT 10", (today,)).fetchall()
    finally:
        conn.close()
    return {"total_rows": total, "today": today, "counts": counts,
            "sample_invalid": [{"ticker": t, "date": d} for t, d in sample]}


def apply_cleanup(db_path, today=None, include_zero_volume=False) -> dict:
    """刪除未來日期/無效 OHLC（及選配零量）列；呼叫端須先備份。"""
    today = today or date.today().isoformat()
    conn = sqlite3.connect(db_path)
    try:
        deleted = {}
        cur = conn.execute("DELETE FROM stock_prices WHERE date > ?", (today,))
        deleted["future_date"] = cur.rowcount
        cur = conn.execute(
            "DELETE FROM stock_prices WHERE close IS NULL OR close <= 0 "
            "OR high IS NULL OR low IS NULL OR high < low")
        deleted["invalid_ohlc"] = cur.rowcount
        if include_zero_volume:
            cur = conn.execute(
                "DELETE FROM stock_prices WHERE volume IS NULL OR volume = 0")
            deleted["zero_or_null_volume"] = cur.rowcount
        conn.commit()
    finally:
        conn.close()
    return {"deleted": deleted, "today": today}
