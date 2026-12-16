#!/usr/bin/env python3
"""TQAI 行情逐檔更新（獨立版，只用 Python 標準函式庫）。

補上 check_market_data.py 只檢查、不更新的缺口。流程：
  1. 從 tqai.db 自動找出行情表與欄位（代碼/日期/OHLC/量），不需先給清單。
  2. 逐檔向 Yahoo Finance（.TW 再試 .TWO）抓「資料庫最新日期之後」的日線。
  3. 預設 dry-run：只印每檔將補幾筆、補到哪天，不寫入。
  4. 加 --write 才寫入：先自動備份原 db、單一交易寫入、只補缺的日期，
     不覆寫既有列。當天（台北時間）未收盤的列預設不寫，避免盤中估計值
     混進正式資料；收盤後要含當天請加 --include-today。

價格口徑：原 data_engine 用 yfinance auto_adjust=True，所以這裡用
adjclose/close 比例調整 OHLC，與原口徑一致；volume 用 Yahoo 原始股數。

安全閘門：若行情表有無法填值的 NOT NULL 欄位（無預設值），直接中止並
列出欄位名，絕不硬寫。表結構不符預期時印出所有表與欄位供對照。

用法：
  python update_market_data.py tqai.db                 # dry-run
  python update_market_data.py tqai.db --write         # 備份後寫入
  python update_market_data.py tqai.db --tickers 2330,0050
"""
import argparse
import json
import shutil
import sqlite3
import sys
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                         "AppleWebKit/537.36 Chrome/120.0 Safari/537.36"}
TAIPEI = timezone(timedelta(hours=8))
CODE_COLS = ("ticker", "code", "symbol", "stock_code", "stock_id")
DATE_COLS = ("date", "trade_date", "trading_date", "datetime", "day")
FIELD_COLS = {
    "open": ("open", "open_price"),
    "high": ("high", "high_price"),
    "low": ("low", "low_price"),
    "close": ("close", "close_price"),
    "volume": ("volume", "vol", "trade_volume"),
}


def table_columns(conn, table):
    """回傳 [(欄名, 型別, notnull, 預設值, pk)]，欄名保留原大小寫。"""
    return [(r[1], r[2], r[3], r[4], r[5])
            for r in conn.execute(f"PRAGMA table_info({table})")]


def find_price_table(conn, wanted=None):
    """找出行情表：同時有代碼、日期與 close 欄，且非名錄表。

    回傳 (表名, {邏輯欄: 實際欄名}, 全部欄位資訊) 或 (None, 候選清單, None)。
    多張候選且未指定 --table 時不猜，回傳候選讓使用者指定。
    """
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")]
    candidates = []
    for table in tables:
        if "directory" in table.lower():
            continue
        cols = table_columns(conn, table)
        lower = {c[0].lower(): c[0] for c in cols}
        mapping = {}
        code = next((lower[c] for c in CODE_COLS if c in lower), None)
        date = next((lower[c] for c in DATE_COLS if c in lower), None)
        if not code or not date:
            continue
        mapping["code"], mapping["date"] = code, date
        for field, names in FIELD_COLS.items():
            hit = next((lower[n] for n in names if n in lower), None)
            if hit:
                mapping[field] = hit
        if "close" in mapping:
            candidates.append((table, mapping, cols))
    if wanted:
        for cand in candidates:
            if cand[0] == wanted:
                return cand
        return None, [c[0] for c in candidates], None
    if len(candidates) == 1:
        return candidates[0]
    return None, [c[0] for c in candidates], None


def unfillable_columns(cols, mapping):
    """NOT NULL、無預設值、又不在我們能填的欄位裡的欄位（id 主鍵除外）。"""
    fillable = set(mapping.values())
    bad = []
    for name, _type, notnull, default, pk in cols:
        if name in fillable:
            continue
        if pk and "INT" in (_type or "").upper():
            continue  # INTEGER PRIMARY KEY 會自動編號
        if notnull and default is None:
            bad.append(name)
    return bad


def existing_dates(conn, table, mapping):
    """回傳 {原始代碼值: set(已有日期字串)}。"""
    out = {}
    rows = conn.execute(
        f'SELECT "{mapping["code"]}", "{mapping["date"]}" FROM "{table}"')
    for code, day in rows:
        if code is None or day is None:
            continue
        out.setdefault(str(code), set()).add(str(day)[:10])
    return out


def parse_yahoo_chart(data):
    """把 Yahoo chart JSON 解析成 [{date, open, high, low, close, volume}]。

    OHLC 以 adjclose/close 比例調整（對齊 yfinance auto_adjust=True）；
    無 adjclose 時用原始價。OHLC 任一缺值的那天整列跳過。
    """
    result = data["chart"]["result"][0]
    stamps = result.get("timestamp") or []
    quote = result["indicators"]["quote"][0]
    adj = (result["indicators"].get("adjclose") or [{}])[0].get("adjclose")
    rows = []
    for i, ts in enumerate(stamps):
        o, h, l, c = (quote[k][i] for k in ("open", "high", "low", "close"))
        if None in (o, h, l, c) or c == 0:
            continue
        factor = (adj[i] / c) if adj and adj[i] else 1.0
        vol = quote.get("volume", [None] * len(stamps))[i]
        if vol == 0 and o == h == l == c:
            continue  # Yahoo 對休市日塞的平盤零量列，不是交易日
        rows.append({
            "date": datetime.fromtimestamp(ts, TAIPEI).strftime("%Y-%m-%d"),
            "open": o * factor, "high": h * factor,
            "low": l * factor, "close": c * factor,
            "volume": int(vol) if vol is not None else None,
        })
    return rows


def fetch_yahoo(ticker, start_date):
    """試 .TW 再試 .TWO，抓 start_date 之後的日線。回傳 (後綴, rows)。"""
    start = datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=TAIPEI)
    period1 = int(start.timestamp())
    period2 = int(datetime.now(TAIPEI).timestamp()) + 86400
    errors = []
    suffixes = ("",) if ticker.startswith("^") else (".TW", ".TWO")
    for suffix in suffixes:
        symbol = urllib.parse.quote(f"{ticker}{suffix}", safe="")
        url = (f"https://query1.finance.yahoo.com/v8/finance/chart/"
               f"{symbol}?period1={period1}&period2={period2}"
               f"&interval=1d&events=div,splits")
        req = urllib.request.Request(url, headers=HEADERS)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.load(resp)
            if not data["chart"]["result"]:
                errors.append(f"{suffix}: 無資料")
                continue
            return suffix, parse_yahoo_chart(data)
        except Exception as exc:
            errors.append(f"{suffix}: {type(exc).__name__}")
    raise RuntimeError("; ".join(errors))


def plan_updates(conn, table, mapping, tickers=None, include_today=False,
                 fetch=fetch_yahoo):
    """回傳 (計畫清單, 失敗清單)。計畫: (原始代碼, 後綴, [待補列])。"""
    today = datetime.now(TAIPEI).strftime("%Y-%m-%d")
    have = existing_dates(conn, table, mapping)
    if tickers:
        have = {t: have.get(t, set()) for t in tickers}
    plans, failed = [], []
    for raw_code in sorted(have):
        dates = have[raw_code]
        ticker = raw_code.strip().upper()
        for suffix in (".TW", ".TWO"):
            if ticker.endswith(suffix):
                ticker = ticker[: -len(suffix)]
        start = max(dates) if dates else "2020-01-01"
        try:
            suffix, rows = fetch(ticker, start)
        except Exception as exc:
            failed.append((raw_code, str(exc)))
            continue
        new = [r for r in rows
               if r["date"] not in dates
               and (include_today or r["date"] < today)]
        plans.append((raw_code, suffix, new))
    return plans, failed


def write_updates(conn, table, mapping, plans):
    """單一交易寫入待補列，回傳寫入筆數。只寫 mapping 有的欄位。"""
    fields = ["code", "date"] + [f for f in FIELD_COLS if f in mapping]
    cols_sql = ", ".join(f'"{mapping[f]}"' for f in fields)
    marks = ", ".join("?" for _ in fields)
    inserted = 0
    with conn:
        for raw_code, _suffix, rows in plans:
            for r in rows:
                values = [raw_code, r["date"]] + [r[f] for f in fields[2:]]
                conn.execute(
                    f'INSERT INTO "{table}" ({cols_sql}) VALUES ({marks})',
                    values)
                inserted += 1
    return inserted


def main():
    parser = argparse.ArgumentParser(description="TQAI 行情逐檔更新")
    parser.add_argument("db", help="tqai.db 路徑")
    parser.add_argument("--write", action="store_true",
                        help="真的寫入（預設 dry-run，只印計畫）")
    parser.add_argument("--include-today", action="store_true",
                        help="含當天列（收盤後才用）")
    parser.add_argument("--tickers", help="只更新這些代碼，逗號分隔")
    parser.add_argument("--table", help="行情表名（多張候選時指定）")
    args = parser.parse_args()

    conn = sqlite3.connect(args.db)
    table, mapping, cols = find_price_table(conn, args.table)
    if table is None:
        print("找不到唯一行情表。候選：" + (", ".join(mapping) or "無"))
        print("資料庫裡的表：")
        for (name,) in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"):
            names = [c[0] for c in table_columns(conn, name)]
            print(f"  {name}: {', '.join(names)}")
        print("用 --table 指定行情表，或把上面這段貼給我對準結構。")
        return 1
    bad = unfillable_columns(cols, mapping)
    if bad:
        print(f"中止：表 {table} 有無法自動填值的 NOT NULL 欄位："
              f"{', '.join(bad)}。把表結構貼給我，我補上填法再寫。")
        return 1
    print(f"行情表：{table}（欄位對應 {mapping}）")

    tickers = ([t.strip().upper() for t in args.tickers.split(",") if t.strip()]
               if args.tickers else None)
    plans, failed = plan_updates(conn, table, mapping, tickers,
                                 args.include_today)
    total = 0
    for raw_code, suffix, rows in plans:
        total += len(rows)
        if rows:
            print(f"  {raw_code}{suffix}: 補 {len(rows)} 筆，"
                  f"{rows[0]['date']} → {rows[-1]['date']}")
        else:
            print(f"  {raw_code}{suffix}: 已是最新，不用補")
    for raw_code, err in failed:
        print(f"  {raw_code}: Yahoo 抓不到（{err}），跳過")
    print(f"\n共 {len(plans)} 檔可查、待補 {total} 筆、"
          f"{len(failed)} 檔失敗。")

    if not args.write:
        print("dry-run，未寫入。確認無誤後加 --write 執行（會先備份）。")
        return 0
    if total == 0:
        print("沒有待補資料，不寫入。")
        return 0
    backup = Path(args.db).with_suffix(
        f".bak-{datetime.now(TAIPEI):%Y%m%d-%H%M%S}.db")
    shutil.copy2(args.db, backup)
    print(f"已備份原檔：{backup}")
    inserted = write_updates(conn, table, mapping, plans)
    tables = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    if "sync_metadata" in tables:
        now = datetime.now(TAIPEI).isoformat()
        with conn:
            for raw_code, suffix, _rows in plans:
                count = conn.execute(
                    f'SELECT COUNT(*) FROM "{table}" WHERE "{mapping["code"]}"=?',
                    (raw_code,)).fetchone()[0]
                conn.execute(
                    "INSERT OR REPLACE INTO sync_metadata "
                    "(ticker, resolved_symbol, last_updated, row_count) "
                    "VALUES (?,?,?,?)",
                    (raw_code, f"{raw_code}{suffix}", now, count))
        print("sync_metadata 已同步更新。")
    print(f"寫入完成：{inserted} 筆。建議再跑 check_market_data.py 驗證。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
