#!/usr/bin/env python3
"""TQAI 股票名錄更新（獨立版，只用 Python 標準函式庫）。

為什麼需要這支：repo 15 的 engines/stock_directory_engine.py 從未在有網路的
環境實測，且有三個會讓第一次執行直接失敗或寫入髒資料的問題：
  1. 沒有檢查 HTTP 狀態 / 被擋頁面。證交所 ISIN 對部分 IP 會回
     "FOR SECURITY REASONS, THIS PAGE CAN NOT BE ACCESSED"（2026-12-12
     實測），原程式會把這種頁面丟給 read_html，錯誤訊息看不出真正原因。
  2. 沒有依 ISIN 頁面的區段（股票 / ETF / 權證…）過濾，只用代碼長度
     4-6 碼過濾，6 碼權證會被當成股票寫進 stock_directory。
  3. refresh_all() 某個市場失敗時只記錄字串，其餘市場照常寫入，
     可能留下「一半新、一半舊」的名錄而不自知。

這支腳本的做法：
  - 先試 ISIN（上市/上櫃/興櫃，含 ETF），偵測被擋頁面並依區段過濾。
  - ISIN 失敗時自動改用官方 OpenAPI JSON（上市 t187ap03_L、
    上櫃 mopsfin_t187ap03_O，免 key；注意：這條路沒有 ETF 與興櫃，
    會在輸出中明確標示，不會假裝齊全）。
  - 預設只印統計與抽查（2330 / 0050），不寫任何檔案。
  - 加 --db 路徑才寫入 tqai.db 的 stock_directory（寫入前自動備份）；
    加 --csv 路徑可另外輸出 CSV。

用法（Windows / macOS / Linux 皆可，不需要 pandas）：
  python refresh_stock_directory.py
  python refresh_stock_directory.py --db tqai.db --csv stock_directory.csv
"""
import argparse
import csv
import json
import re
import shutil
import sqlite3
import sys
import urllib.request
from datetime import datetime
from html.parser import HTMLParser

ISIN_URLS = {
    "listed": "https://isin.twse.com.tw/isin/C_public.jsp?strMode=2",
    "otc": "https://isin.twse.com.tw/isin/C_public.jsp?strMode=4",
    "emerging": "https://isin.twse.com.tw/isin/C_public.jsp?strMode=5",
}
OPENAPI = {
    "listed": "https://openapi.twse.com.tw/v1/opendata/t187ap03_L",
    "otc": "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O",
}
SUFFIX = {"listed": ".TW", "otc": ".TWO", "emerging": ".TWO"}
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                         "AppleWebKit/537.36 Chrome/120.0 Safari/537.36"}
# ISIN 頁面中要保留的區段；權證、公司債等區段一律排除
KEEP_SECTIONS = ("股票", "ETF", "受益證券", "存託憑證")


def fetch(url, encoding=None):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read()
    if encoding:
        return raw.decode(encoding, errors="replace")
    return raw.decode("utf-8", errors="replace")


class TableParser(HTMLParser):
    """把頁面中所有 <table> 解析成 list[list[str]]。"""

    def __init__(self):
        super().__init__()
        self.tables, self._table, self._row, self._cell = [], None, None, None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._table = []
        elif tag == "tr" and self._table is not None:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None:
            self._row.append("".join(self._cell).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self._table.append(self._row)
            self._row = None
        elif tag == "table" and self._table is not None:
            self.tables.append(self._table)
            self._table = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def parse_isin(html, market):
    if "FOR SECURITY REASONS" in html or "無法呈現" in html:
        raise RuntimeError("ISIN 回傳安全攔截頁（此 IP 被擋），不是資料頁")
    parser = TableParser()
    parser.feed(html)
    if not parser.tables:
        raise RuntimeError("ISIN 頁面沒有表格，格式可能已變動")
    rows = max(parser.tables, key=len)
    header = rows[0]
    industry_idx = next((i for i, c in enumerate(header) if "產業別" in c), None)
    records, section = [], ""
    for row in rows[1:]:
        cell = row[0].strip() if row else ""
        # 區段標題列：第一欄是區段名、其餘欄位空白
        if cell and all(not c.strip() for c in row[1:]):
            section = cell
            continue
        if section and not any(k in section for k in KEEP_SECTIONS):
            continue
        parts = re.split(r"[\u3000\s]+", cell, maxsplit=1)
        if len(parts) != 2:
            continue
        code, name = parts[0].strip(), parts[1].strip()
        if not re.fullmatch(r"[0-9A-Za-z]{4,6}", code) or not name:
            continue
        industry = row[industry_idx].strip() if industry_idx is not None and len(row) > industry_idx else ""
        is_etf = "ETF" in industry.upper() or "受益" in industry or "ETF" in section.upper()
        records.append(dict(code=code, name=name, market=market,
                            industry=industry, is_etf=bool(is_etf),
                            yf_suffix=SUFFIX[market]))
    if not records:
        raise RuntimeError(f"ISIN {market} 解析出 0 筆，請檢查頁面格式")
    return records


def parse_openapi(payload, market):
    records = []
    for r in payload:
        code = str(r.get("公司代號") or r.get("SecuritiesCompanyCode") or "").strip()
        name = str(r.get("公司簡稱") or r.get("CompanyAbbreviation")
                   or r.get("公司名稱") or r.get("CompanyName") or "").strip()
        industry = str(r.get("產業別") or r.get("SecuritiesIndustryCode") or "").strip()
        if code and name:
            records.append(dict(code=code, name=name, market=market,
                                industry=industry, is_etf=False,
                                yf_suffix=SUFFIX[market]))
    if not records:
        raise RuntimeError(f"OpenAPI {market} 解析出 0 筆")
    return records


def collect():
    """回傳 (records, 來源說明)。ISIN 三市場全成功才用 ISIN，否則整體改 OpenAPI，
    避免一半新一半舊。"""
    try:
        records = []
        for market, url in ISIN_URLS.items():
            got = parse_isin(fetch(url, encoding="big5"), market)
            print(f"  ISIN {market}: {len(got)} 筆（ETF {sum(r['is_etf'] for r in got)} 筆）")
            records += got
        return records, "ISIN（上市/上櫃/興櫃，含 ETF）"
    except Exception as e:
        print(f"  ISIN 失敗：{e}\n  改用官方 OpenAPI 備援…")
    records = []
    for market, url in OPENAPI.items():
        got = parse_openapi(json.loads(fetch(url)), market)
        print(f"  OpenAPI {market}: {len(got)} 筆")
        records += got
    return records, "OpenAPI 備援（只有上市/上櫃公司，缺 ETF 與興櫃）"


def write_db(records, db_path, source=""):
    backup = f"{db_path}.backup-{datetime.now():%Y%m%d%H%M%S}"
    shutil.copyfile(db_path, backup)
    print(f"已備份原資料庫：{backup}")
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS stock_directory (
            code TEXT NOT NULL, market TEXT NOT NULL, name TEXT,
            industry TEXT, is_etf INTEGER DEFAULT 0, yf_suffix TEXT,
            last_updated TEXT, PRIMARY KEY (code, market))""")
        now = datetime.now().isoformat()
        markets = sorted({r["market"] for r in records})
        for m in markets:
            conn.execute("DELETE FROM stock_directory WHERE market = ?", (m,))
        cols = {row[1] for row in conn.execute("PRAGMA table_info(stock_directory)")}
        official = source.startswith("ISIN")
        if {"etf_classification_status", "etf_source"} <= cols:
            conn.executemany(
                "INSERT OR REPLACE INTO stock_directory "
                "(code, market, name, industry, is_etf, yf_suffix, last_updated, "
                "etf_classification_status, etf_source) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                [(r["code"], r["market"], r["name"], r["industry"],
                  int(r["is_etf"]), r["yf_suffix"], now,
                  "official" if official else "unknown",
                  "TWSE ISIN" if official else "OpenAPI fallback")
                 for r in records])
        else:
            conn.executemany(
                "INSERT OR REPLACE INTO stock_directory "
                "(code, market, name, industry, is_etf, yf_suffix, last_updated) "
                "VALUES (?,?,?,?,?,?,?)",
                [(r["code"], r["market"], r["name"], r["industry"],
                  int(r["is_etf"]), r["yf_suffix"], now) for r in records])
        conn.commit()
        total = conn.execute("SELECT COUNT(*) FROM stock_directory").fetchone()[0]
        print(f"已寫入，stock_directory 目前共 {total} 列")
    finally:
        conn.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", help="tqai.db 路徑；不給就只檢查、不寫入")
    ap.add_argument("--csv", help="另外輸出 CSV 的路徑")
    args = ap.parse_args()

    print("抓取股票名錄…")
    records, source = collect()
    by_code = {r["code"]: r for r in records}
    print(f"\n來源：{source}，共 {len(records)} 筆")
    for probe in ("2330", "0050"):
        r = by_code.get(probe)
        print(f"抽查 {probe}: " + (f"{r['name']}（{r['market']}, ETF={r['is_etf']}）"
                                   if r else "查無此代碼 ⚠️"))
    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(records[0]))
            w.writeheader()
            w.writerows(records)
        print(f"已輸出 {args.csv}")
    if args.db:
        write_db(records, args.db, source)
    else:
        print("\n（未指定 --db，沒有寫入任何資料庫；確認筆數合理後再加 --db tqai.db）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
