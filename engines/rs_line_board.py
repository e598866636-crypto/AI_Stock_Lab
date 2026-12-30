# -*- coding: utf-8 -*-
"""RS 線領先榜＋漲跌量比＋波動百分位（v2.10.2）。

概念借鏡公開工具 RS Line（個股/大盤比值線創高先於股價）、
U/D Volume Ratio、歷史波動率百分位使用方式，原創實作。
只用本機快取日K與 ^TWII；基準缺失明示不可算，不以舊值冒充。
條件逐項列示、不合成新分數；狀態描述，非買賣建議。
"""
LOGIC_VERSION = 126  # v2.11.8

BOARDS = ("rs_leading", "ud_volume", "low_vol_percentile")


def _hv_percentile(close):
    """HV20 今日值在近250個HV20（含今日恰250）中的百分位；樣本不足回 (None, n)。"""
    import numpy as np
    rets = np.log(close[1:] / close[:-1])
    if len(rets) < 40:
        return None, 0
    hv = np.array([rets[i - 19:i + 1].std(ddof=1) * (252 ** 0.5)
                   for i in range(19, len(rets))])
    window = hv[-250:]
    if len(window) < 20:
        return None, len(window)
    pct = float((window <= window[-1]).mean() * 100)
    return round(pct, 1), len(window)


def build_rs_line_boards(prices, names=None, min_bars=120, top_n=20):
    """prices 含 ^TWII 與個股。回傳 as_of/eligible/excluded_nonrep/boards。"""
    import pandas as pd
    names = names or {}
    empty = {"as_of": None, "eligible": 0, "excluded_nonrep": 0,
             "excluded_anomaly_unadjusted": 0, "anomaly_tickers": [],
             "benchmark_ok": False,
             "boards": {k: pd.DataFrame() for k in BOARDS},
             "counts": {k: 0 for k in BOARDS}}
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
    from engines.representative_date import modal_date
    as_of, _ = modal_date(latest)
    if as_of not in bench_close:
        empty.update({"as_of": as_of})
        return empty
    rows, excluded = [], 0
    anomaly, anomaly_tickers = 0, []
    for ticker, grp in stocks.groupby("ticker"):
        if len(grp) < min_bars:
            continue
        if str(grp["date"].iloc[-1]) != as_of:
            excluded += 1
            continue
        from engines.anomaly_filter import anomaly_reason as _anom
        if _anom(grp["close"].tolist(),
                 grp["volume"].tolist() if "volume" in grp.columns else None):
            anomaly += 1
            anomaly_tickers.append(str(ticker))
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
            "相對MA60%": round(float((close[-1] / ma60 - 1) * 100), 2) if ma60 > 0 else None,
            "日期": as_of,
            "_rs_lead": bool(rs_new_high and dist_hi is not None
                             and dist_hi <= -3),
            "_ud": bool(ud is not None and ud >= 1.5
                        and close[-1] > ma60),
            "_lowvol": bool(hv_pct is not None and hv_pct <= 20
                            and close[-1] > ma60),
        })
    if not rows:
        empty.update({"as_of": as_of, "eligible": anomaly, "computable": 0,
                      "excluded_nonrep": excluded,
                      "excluded_anomaly_unadjusted": anomaly,
                      "anomaly_tickers": anomaly_tickers,
                      "benchmark_ok": True})
        return empty
    base = pd.DataFrame(rows)
    flags = ["_rs_lead", "_ud", "_lowvol"]

    _totals = []

    def _board(flag, sort_col, ascending=False):
        _totals.append(int(base[flag].sum()))
        out = base[base[flag]].sort_values(sort_col, ascending=ascending)
        return out.drop(columns=flags).head(top_n).reset_index(drop=True)

    boards = {
        "rs_leading": _board("_rs_lead", "距52週高%"),
        "ud_volume": _board("_ud", "漲跌量比50日"),
        "low_vol_percentile": _board("_lowvol", "HV百分位", True),
    }
    return {"as_of": as_of, "eligible": len(base) + anomaly, "computable": len(base),
            "excluded_anomaly_unadjusted": anomaly,
            "anomaly_tickers": anomaly_tickers,
            "excluded_nonrep": excluded, "benchmark_ok": True,
            "boards": boards,
            "counts": dict(zip(boards, _totals))}


def scan_rs_line_boards(db_path=None, top_n=20):
    """由本機 DB 快取尾端計算（共用 loader，保留 ^TWII，v2.10.3）。"""
    from engines.price_tail_loader import load_price_tail, filter_non_etf
    prices, names, etf = load_price_tail(db_path)
    return build_rs_line_boards(
        filter_non_etf(prices, etf, keep_benchmark=True),
        names=names, top_n=top_n)
