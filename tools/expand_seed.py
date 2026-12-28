"""種子行情擴充（v2.9.71）。

封裝 DB 原 25 檔（至 2026-12-16，約 3.9MB）。評估：每檔約 580 根
日K ≈ 0.15MB；擴至 50 檔約 7-8MB，ZIP 增約 2MB（壓縮後），換取
雲端冷啟動/離線時較廣樣本（仍非全市場，須明示種子日期與檔數）。
擴至全市場（1,800 檔）需約 270MB，不適合封裝，靠程式自動同步。

用法：python tools/expand_seed.py [--write] [--end YYYY-MM-DD]
預設 dry-run 只抓取驗證不寫入；--write 先備份再交易寫入。
價格基礎與主程式一致：Yahoo Finance auto_adjust=True（調整後 OHLC）。
"""
import argparse
import shutil
import sqlite3
import sys
from datetime import datetime, timezone, timedelta

SEED_ADDITIONS = ["2002", "2882", "2891", "1301", "1303", "1326", "2207",
                  "2303", "2327", "2345", "2357", "2395", "2409", "2474",
                  "2609", "2615", "2801", "2884", "2886", "2890", "2912",
                  "3008", "3045", "3481", "4938"]
START = "2024-07-26"


def fetch(symbol, end):
    import yfinance as yf
    df = yf.download(symbol, start=START, end=end, interval="1d",
                     auto_adjust=True, progress=False, threads=False, timeout=30)
    if df is None or df.empty:
        return None
    if hasattr(df.columns, "levels"):
        df.columns = [c[0] for c in df.columns]
    return df


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--db", default=__import__("engines.config",fromlist=["DEFAULT_DB_PATH"]).DEFAULT_DB_PATH)
    ap.add_argument("--end", default="2026-12-25", help="exclusive end date")
    args = ap.parse_args()
    conn = sqlite3.connect(args.db)
    existing = {r[0]: r[1] for r in conn.execute(
        "SELECT ticker, resolved_symbol FROM sync_metadata")}
    directory = {r[0]: r[1] for r in conn.execute(
        "SELECT code, yf_suffix FROM stock_directory")}
    targets = dict(existing)
    for code in SEED_ADDITIONS:
        targets.setdefault(code, code + directory.get(code, ".TW"))
    print(f"targets={len(targets)} existing={len(existing)} new={len(targets)-len(existing)}")
    fetched = {}
    for code, symbol in sorted(targets.items()):
        df = fetch(symbol, args.end)
        if df is None:
            print(f"FAIL {code} {symbol}"); continue
        rows = []
        for ts, r in df.iterrows():
            try:
                vals = [float(r[c]) for c in ("Open", "High", "Low", "Close", "Volume")]
            except (KeyError, TypeError, ValueError):
                continue
            if vals[3] <= 0:
                continue
            # Yahoo 會在颱風臨時休市日給假列，依假日曆剔除
            try:
                from engines.market_calendar import is_trading_day
                if not is_trading_day(ts.date()):
                    continue
            except Exception:
                pass
            rows.append((code, ts.strftime("%Y-%m-%d"), *vals, 0))
        fetched[code] = (symbol, rows)
        print(f"{code} {symbol} rows={len(rows)} {rows[0][1]}..{rows[-1][1]} close={rows[-1][5]}")
    if not args.write:
        print("dry-run only; use --write to insert")
        return 0
    backup = args.db + ".bak-before-seed-expand"
    shutil.copy2(args.db, backup)
    print("backup", backup)
    now = datetime.now(timezone(timedelta(hours=8))).isoformat()
    with conn:
        for code, (symbol, rows) in fetched.items():
            conn.executemany(
                "INSERT OR REPLACE INTO stock_prices VALUES (?,?,?,?,?,?,?,?)", rows)
            conn.execute(
                "INSERT OR REPLACE INTO sync_metadata VALUES (?,?,?,?)",
                (code, symbol, now, len(rows)))
    print(conn.execute(
        "SELECT COUNT(DISTINCT ticker), MIN(date), MAX(date), COUNT(*) FROM stock_prices"
    ).fetchone())
    return 0


if __name__ == "__main__":
    sys.exit(main())
