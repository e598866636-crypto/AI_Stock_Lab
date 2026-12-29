# -*- coding: utf-8 -*-
"""共用尾端行情 loader（v2.10.3 效能）。

異常/型態/RS 三榜原各自全表讀 stock_prices；改共用此 loader：
SQL 視窗函數只取每檔最近 bars 根（預設 320，涵蓋 52 週+緩衝），
並以 DB mtime+size 為鍵做程序內快取，同輪多榜共用同一份尾端資料。
回傳 (prices_df, names_dict, etf_set)；ETF 排除由呼叫端依需求決定。
"""
LOGIC_VERSION = 103

_CACHE = {}


def _db_sig(path):
    import os
    try:
        st = os.stat(path)
        return (path, st.st_mtime_ns, st.st_size)
    except OSError:
        return (path, None, None)


def load_price_tail(db_path=None, bars=320):
    import sqlite3
    import pandas as pd
    from engines.config import resolve_db_path
    path = resolve_db_path(db_path)
    key = (_db_sig(path), int(bars))
    if key in _CACHE:
        prices, names, etf = _CACHE[key]
        return prices.copy(), dict(names), set(etf)
    conn = sqlite3.connect(path)
    try:
        prices = pd.read_sql(
            "SELECT ticker,date,open,high,low,close,volume FROM ("
            " SELECT *, ROW_NUMBER() OVER (PARTITION BY ticker"
            " ORDER BY date DESC) AS _rn FROM stock_prices)"
            " WHERE _rn <= ? ORDER BY ticker,date",
            conn, params=(int(bars),))
        try:
            directory = pd.read_sql(
                "SELECT code,name,is_etf FROM stock_directory", conn)
        except Exception:
            directory = pd.DataFrame(columns=["code", "name", "is_etf"])
    finally:
        conn.close()
    names = dict(zip(directory["code"].astype(str), directory["name"])) \
        if len(directory) else {}
    etf = {str(c) for c, v in zip(directory.get("code", []),
                                  directory.get("is_etf", []))
           if str(v).strip() in ("1", "1.0", "True", "true")}
    _CACHE.clear()
    _CACHE[key] = (prices, names, etf)
    return prices.copy(), dict(names), set(etf)


def filter_non_etf(prices, etf, keep_benchmark=False):
    """排除名錄 ETF 與 00 開頭代碼慣例；keep_benchmark 保留 ^TWII。"""
    import re
    keep = [t for t in prices["ticker"].astype(str).unique()
            if (keep_benchmark and t == "^TWII")
            or (t not in etf
                and not re.match(r"^00\d{2,4}[A-Za-z]{0,2}$", t)
                and not t.startswith("^"))]
    return prices[prices["ticker"].astype(str).isin(keep)]
