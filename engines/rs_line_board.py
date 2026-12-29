# -*- coding: utf-8 -*-
"""RS 線領先榜＋漲跌量比＋波動百分位（v2.10.2）。

概念借鏡公開工具 RS Line（個股/大盤比值線創高先於股價）、
U/D Volume Ratio、歷史波動率百分位使用方式，原創實作。
只用本機快取日K與 ^TWII；基準缺失明示不可算，不以舊值冒充。
條件逐項列示、不合成新分數；狀態描述，非買賣建議。
"""
LOGIC_VERSION = 102

BOARDS = ("rs_leading", "ud_volume", "low_vol_percentile")


def _hv_percentile(close):
    """HV20 今日值在過去252個HV20中的百分位；樣本不足回 (None, n)。"""
    import numpy as np
    rets = np.log(close[1:] / close[:-1])
    if len(rets) < 40:
        return None, 0
    hv = np.array([rets[i - 19:i + 1].std(ddof=1) * (252 ** 0.5)
                   for i in range(19, len(rets))])
    window = hv[-252:]
    if len(window) < 20:
        return None, len(window)
    pct = float((window <= window[-1]).mean() * 100)
    return round(pct, 1), len(window)


def build_rs_line_boards(prices, names=None, min_bars=120, top_n=20):
    """prices 含 ^TWII 與個股。回傳 as_of/eligible/excluded_nonrep/boards。"""
    import pandas as pd
    names = names or {}
    empty = {"as_of": None, "eligible": 0, "excluded_nonrep": 0,
             "benchmark_ok": False,
             "boards": {k: pd.DataFrame() for k in BOARDS}}
    if prices is None or len(prices) == 0:
        return empty
    df = prices.copy()
    df["date"] = df["date"].astype(str).str[:10]
    for c in ("open", "high", "low", "close", "volume"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["close"]).sort_values(["ticker", "date"])
    bench = df[df["ticker"].astype(str) == "^TWII"]
    if bench.empty:
        return empty
    bench_close = dict(zip(bench["date"], bench["close"]))
    stocks = df[~df["ticker"].astype(str).str.startswith("^")]
    if stocks.empty:
        return empty
    latest = stocks.groupby("ticker")["date"].max()
    as_of = str(latest.value_counts().index[0])
    if as_of not in bench_close:
        empty.update({"as_of": as_of})
        return empty
    rows, excluded = [], 0
    for ticker, grp in stocks.groupby("ticker"):
        if len(grp) < min_bars:
            continue
        if str(grp["date"].iloc[-1]) != as_of:
            excluded += 1
            continue
        g = grp[grp["date"].isin(bench_close)]
        if len(g) < min_bars:
            continue
        close = g["close"].to_numpy(dtype=float)
        vol = g["volume"].fillna(0).to_numpy(dtype=float)
        bclose = g["date"].map(bench_close).to_numpy(dtype=float)
        rs = close / bclose
        rs_hi = float(rs[-250:-1].max()) if len(rs) > 1 else float(rs[-1])
        rs_new_high = bool(rs[-1] >= rs_hi)
        dist_rs_hi = (rs[-1] / rs_hi - 1) * 100 if rs_hi > 0 else None
        hi52 = float(g["high"].iloc[-253:-1].max())
        dist_hi = (close[-1] / hi52 - 1) * 100 if hi52 > 0 else None
        # U/D 量比 50日
        chg = close[1:] - close[:-1]
        v50, c50 = vol[-50:], chg[-50:]
        up_v = float(v50[c50 > 0].sum())
        down_v = float(v50[c50 < 0].sum())
        ud = up_v / down_v if down_v > 0 else None
        ma60 = float(close[-60:].mean())
        hv_pct, hv_n = _hv_percentile(close)
        rows.append({
            "代號": str(ticker), "名稱": names.get(str(ticker), ""),
            "收盤": round(float(close[-1]), 2),
            "RS距高%": round(dist_rs_hi, 2) if dist_rs_hi is not None else None,
            "距52週高%": round(dist_hi, 2) if dist_hi is not None else None,
            "漲跌量比50日": round(ud, 2) if ud is not None else None,
            "HV百分位": hv_pct, "HV樣本": hv_n,
            "日期": as_of,
            "_rs_lead": bool(rs_new_high and dist_hi is not None
                             and dist_hi <= -3),
            "_ud": bool(ud is not None and ud >= 1.5
                        and close[-1] > ma60),
            "_lowvol": bool(hv_pct is not None and hv_pct <= 20
                            and close[-1] > ma60),
        })
    if not rows:
        empty.update({"as_of": as_of, "excluded_nonrep": excluded,
                      "benchmark_ok": True})
        return empty
    base = pd.DataFrame(rows)
    flags = ["_rs_lead", "_ud", "_lowvol"]

    def _board(flag, sort_col, ascending=False):
        out = base[base[flag]].sort_values(sort_col, ascending=ascending)
        return out.drop(columns=flags).head(top_n).reset_index(drop=True)

    boards = {
        "rs_leading": _board("_rs_lead", "距52週高%"),
        "ud_volume": _board("_ud", "漲跌量比50日"),
        "low_vol_percentile": _board("_lowvol", "HV百分位", True),
    }
    return {"as_of": as_of, "eligible": len(base),
            "excluded_nonrep": excluded, "benchmark_ok": True,
            "boards": boards}


def scan_rs_line_boards(db_path=None, top_n=20):
    """由本機 DB 快取計算；ETF 以名錄 is_etf/00 開頭排除，保留 ^TWII。"""
    import re
    import sqlite3
    import pandas as pd
    from engines.config import resolve_db_path
    conn = sqlite3.connect(resolve_db_path(db_path))
    try:
        prices = pd.read_sql(
            "SELECT ticker,date,open,high,low,close,volume FROM stock_prices",
            conn)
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
    keep = [t for t in prices["ticker"].astype(str).unique()
            if t == "^TWII" or (t not in etf
                                and not re.match(r"^00\d{2,4}[A-Za-z]{0,2}$", t))]
    return build_rs_line_boards(
        prices[prices["ticker"].astype(str).isin(keep)],
        names=names, top_n=top_n)
