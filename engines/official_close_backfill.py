# -*- coding: utf-8 -*-
"""官方收盤表補齊當日K（v2.9.90）：只補缺日、不覆寫既有列；
OHLC 不齊不寫（不以收盤冒充開高低）。"""
import sqlite3
from engines.config import DEFAULT_DB_PATH

def backfill_official_bars(rows, bar_date, db_path=None):
    db_path = db_path or DEFAULT_DB_PATH
    written = skipped = 0
    with sqlite3.connect(db_path) as conn:
        for r in rows or []:
            o,h,l,c = r.get("open"),r.get("high"),r.get("low"),r.get("close")
            if None in (o,h,l,c) or not (l<=min(o,c)<=max(o,c)<=h) or l<=0:
                skipped+=1; continue
            cur=conn.execute(
              "INSERT OR IGNORE INTO stock_prices(ticker,date,open,high,low,close,volume,is_intraday_estimate) VALUES(?,?,?,?,?,?,?,0)",
              (str(r["code"]),str(bar_date)[:10],o,h,l,c,r.get("volume") or 0))
            written+=cur.rowcount; skipped+= 0 if cur.rowcount else 1
    return {"written":written,"skipped":skipped,"date":str(bar_date)[:10]}
