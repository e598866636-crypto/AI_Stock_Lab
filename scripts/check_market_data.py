#!/usr/bin/env python3
"""TQAI 行情新鮮度檢查（獨立版，只用 Python 標準函式庫，只讀不寫）。

為什麼需要這支：更新行情原本卡在「要先提供 25 檔代碼清單」。其實代碼
就在 tqai.db 裡，這支腳本直接從資料庫讀出所有代碼與每檔最新日期，
再逐檔對 Yahoo Finance（.TW / .TWO）查最近交易日，印出哪幾檔落後、
落後到哪一天。不需要先給清單，也不會修改任何資料。

用法（Windows / macOS / Linux 皆可，不需要 pandas / yfinance）：
  python check_market_data.py tqai.db
  python check_market_data.py tqai.db --tickers 2330,0050   # 只查指定代碼
"""
import argparse
import json
import sqlite3
import sys
import urllib.request
from datetime import datetime, timezone, timedelta

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                         "AppleWebKit/537.36 Chrome/120.0 Safari/537.36"}
TAIPEI = timezone(timedelta(hours=8))
CODE_COLS = ("ticker", "code", "symbol", "stock_code", "stock_id")
DATE_COLS = ("date", "trade_date", "trading_date", "datetime", "day")


def find_price_tables(conn):
    """找出同時有代碼欄與日期欄的表，回傳 [(表名, 代碼欄, 日期欄)]。"""
    found = []
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")]
    for table in tables:
        cols = [r[1].lower() for r in conn.execute(f"PRAGMA table_info({table})")]
        code = next((c for c in CODE_COLS if c in cols), None)
        date = next((c for c in DATE_COLS if c in cols), None)
        if code and date and "directory" not in table.lower():
            found.append((table, code, date))
    return found


def latest_in_db(conn, tables):
    """回傳 {代碼: 資料庫裡的最新日期字串}，跨所有行情表取最大值。"""
    latest = {}
    for table, code, date in tables:
        rows = conn.execute(
            f"SELECT {code}, MAX({date}) FROM {table} GROUP BY {code}")
        for ticker, max_date in rows:
            if ticker is None or max_date is None:
                continue
            ticker = str(ticker).strip().upper()
            max_date = str(max_date)[:10]
            if ticker not in latest or max_date > latest[ticker]:
                latest[ticker] = max_date
    return latest


def latest_on_yahoo(ticker):
    """試 .TW 再試 .TWO，回傳 (後綴, 最近交易日 YYYY-MM-DD) 或 (None, 錯誤)。"""
    errors = []
    for suffix in (".TW", ".TWO"):
        url = (f"https://query1.finance.yahoo.com/v8/finance/chart/"
               f"{ticker}{suffix}?range=10d&interval=1d")
        req = urllib.request.Request(url, headers=HEADERS)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.load(resp)
            result = data["chart"]["result"][0]
            stamps = result.get("timestamp") or []
            if not stamps:
                errors.append(f"{suffix}: 無資料")
                continue
            day = datetime.fromtimestamp(stamps[-1], TAIPEI).strftime("%Y-%m-%d")
            return suffix, day
        except Exception as exc:  # 網路或代碼不存在都往下試另一個後綴
            errors.append(f"{suffix}: {type(exc).__name__}")
    return None, "; ".join(errors)


def main():
    parser = argparse.ArgumentParser(description="TQAI 行情新鮮度檢查（只讀）")
    parser.add_argument("db", help="tqai.db 路徑")
    parser.add_argument("--tickers", help="只查這些代碼，逗號分隔，例如 2330,0050")
    args = parser.parse_args()

    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    tables = find_price_tables(conn)
    if not tables:
        print("找不到同時有代碼欄與日期欄的行情表。資料庫裡的表：")
        for (name,) in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"):
            cols = [r[1] for r in conn.execute(f"PRAGMA table_info({name})")]
            print(f"  {name}: {', '.join(cols)}")
        print("把上面這段貼給我，我就能對準正確的表名與欄位。")
        return 1
    print("行情表：" + "、".join(t for t, _, _ in tables))

    in_db = latest_in_db(conn, tables)
    if args.tickers:
        wanted = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
        in_db = {t: in_db.get(t, "（資料庫無此代碼）") for t in wanted}
    if not in_db:
        print("行情表裡沒有任何代碼，資料可能是空的。")
        return 1

    print(f"\n共 {len(in_db)} 檔，逐檔對 Yahoo 查最近交易日…\n")
    stale, fresh, failed = [], [], []
    for ticker in sorted(in_db):
        suffix, yahoo_day = latest_on_yahoo(ticker)
        db_day = in_db[ticker]
        if suffix is None:
            failed.append(ticker)
            print(f"  {ticker}: 資料庫最新 {db_day}，Yahoo 查不到（{yahoo_day}）")
        elif db_day >= yahoo_day:
            fresh.append(ticker)
            print(f"  {ticker}{suffix}: 資料庫最新 {db_day}，已是最近交易日")
        else:
            stale.append(ticker)
            print(f"  {ticker}{suffix}: 資料庫最新 {db_day}，"
                  f"最近交易日 {yahoo_day}，落後")
    print(f"\n結果：{len(fresh)} 檔最新、{len(stale)} 檔落後、"
          f"{len(failed)} 檔查不到。")
    if stale:
        print("落後清單：" + ",".join(stale))
        print("把這段輸出貼給我，我就用這份清單寫逐檔更新，不用你另外整理。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
