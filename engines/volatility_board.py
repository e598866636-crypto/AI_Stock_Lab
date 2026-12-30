# -*- coding: utf-8 -*-
"""波動狀態・HV百分位・ATR榜（v2.12.6）。

概念借鏡公開工具 ATR/HV 百分位與波動擴張收縮使用方式，原創實作。
只用本機快取調整後日K：ATR14% = 近14日真實波幅平均/收盤，
ATR14%百分位 = 目前ATR14%在近250根ATR14%序列中的百分位；
HV20 = 近20日日報酬標準差×√252 年化；HV百分位 = 目前HV20
在近250根HV20序列中的百分位（含今日恰250根，視窗不足列實際根數）；
波動擴張比 = HV5/HV60。條件逐項列示、不合成新分數；
狀態描述非買賣建議，低波動不代表即將突破。
異常列排除同共用口徑（engines.anomaly_filter）。
"""
LOGIC_VERSION = 126  # v2.12.6 波動狀態/HV百分位/ATR榜
BOARDS = ("vol_squeeze", "vol_expansion", "high_atr", "vol_calm_uptrend")


def _hv(rets, n):
    import math
    seg = rets[-n:]
    if len(seg) < 2:
        return None
    m = sum(seg) / len(seg)
    var = sum((x - m) ** 2 for x in seg) / (len(seg) - 1)
    return math.sqrt(var) * math.sqrt(252) * 100


def build_volatility_boards(prices, names=None, min_bars=120, top_n=20):
    import pandas as pd
    names = names or {}
    empty = {"as_of": None, "eligible": 0, "computable": 0,
             "excluded_invalid_price": 0, "excluded_nonrep": 0,
             "excluded_anomaly_unadjusted": 0, "anomaly_tickers": [],
             "boards": {k: pd.DataFrame() for k in BOARDS},
             "counts": {k: 0 for k in BOARDS}}
    if prices is None or len(prices) == 0:
        return empty
    df = prices.copy()
    df["date"] = df["date"].astype(str).str[:10]
    for c in ("open", "high", "low", "close", "volume"):
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["close"]).sort_values(["ticker", "date"])
    if df.empty:
        return empty
    latest = df.groupby("ticker")["date"].max()
    from engines.representative_date import modal_date
    as_of, _ = modal_date(latest)
    rows, excluded, eligible, invalid = [], 0, 0, 0
    anomaly, anomaly_tickers = 0, []
    for ticker, grp in df.groupby("ticker"):
        if len(grp) < min_bars:
            continue
        if str(grp["date"].iloc[-1]) != as_of:
            excluded += 1
            continue
        eligible += 1
        c = grp["close"].to_numpy(dtype=float)
        h = grp["high"].to_numpy(dtype=float) if "high" in grp else c
        lo = grp["low"].to_numpy(dtype=float) if "low" in grp else c
        if c[-1] <= 0 or c[-2] <= 0 or (c[-250:] <= 0).any():
            invalid += 1
            continue
        v = (grp["volume"].fillna(0).to_numpy(dtype=float)
             if "volume" in grp.columns else None)
        from engines.anomaly_filter import anomaly_reason as _anom
        if _anom(c.tolist(), v.tolist() if v is not None else None):
            anomaly += 1
            anomaly_tickers.append(str(ticker))
            continue
        # ATR14%
        trs = []
        for i in range(len(c) - 14, len(c)):
            trs.append(max(h[i] - lo[i], abs(h[i] - c[i - 1]),
                           abs(lo[i] - c[i - 1])))
        atr_pct = float(sum(trs) / len(trs) / c[-1] * 100)
        # ATR14% 百分位：近250根（含今日恰250）ATR14% 序列
        _tr_all = [max(h[i] - lo[i], abs(h[i] - c[i - 1]),
                       abs(lo[i] - c[i - 1])) for i in range(1, len(c))]
        _atr_series = [float(sum(_tr_all[i - 14:i]) / 14 / c[i] * 100)
                       for i in range(14, len(c)) if c[i] > 0][-250:]
        atr_pctile = (float(sum(1 for x in _atr_series if x <= atr_pct)
                            / len(_atr_series) * 100)
                      if _atr_series else None)
        rets = [float(c[i] / c[i - 1] - 1) for i in range(1, len(c))]
        hv20 = _hv(rets, 20)
        hv5 = _hv(rets, 5)
        hv60 = _hv(rets, 60)
        if hv20 is None or hv5 is None or hv60 is None or hv60 <= 0:
            invalid += 1
            continue
        # HV20 百分位：近250根HV20序列（含今日恰250，需至少60個HV值）
        hv_series = []
        start = max(20, len(rets) - 249)
        for end in range(start, len(rets) + 1):
            val = _hv(rets[:end], 20)
            if val is not None:
                hv_series.append(val)
        if len(hv_series) < 60:
            invalid += 1
            continue
        pct = float(sum(1 for x in hv_series if x <= hv20)
                    / len(hv_series) * 100)
        ma60 = float(c[-60:].mean())
        ret20 = float((c[-1] / c[-21] - 1) * 100)
        vol_ratio = (float(v[-1] / v[-21:-1].mean())
                     if v is not None and v[-21:-1].mean() > 0 else None)
        rows.append({
            "代號": str(ticker), "名稱": names.get(str(ticker), ""),
            "收盤": round(float(c[-1]), 2),
            "漲跌%（對前收）": round(float((c[-1] / c[-2] - 1) * 100), 2),
            "ATR14%": round(atr_pct, 2),
            "ATR14%百分位": round(atr_pctile, 1) if atr_pctile is not None else None,
            "ATR視窗根數": len(_atr_series),
            "HV20年化%": round(hv20, 2),
            "HV20百分位": round(pct, 1),
            "HV視窗根數": len(hv_series),
            "波動擴張比HV5/HV60": round(hv5 / hv60, 2),
            "近20日報酬%": round(ret20, 2),
            "相對MA60%": round(float((c[-1] / ma60 - 1) * 100), 2),
            "量比20日": round(vol_ratio, 2) if vol_ratio is not None else None,
            "日期": as_of,
        })
    if not rows:
        empty.update({"as_of": as_of, "eligible": eligible,
                      "excluded_invalid_price": invalid,
                      "excluded_anomaly_unadjusted": anomaly,
                      "anomaly_tickers": anomaly_tickers,
                      "excluded_nonrep": excluded})
        return empty
    base = pd.DataFrame(rows)
    totals = []

    def _board(mask, sort_cols, ascending):
        totals.append(int(mask.sum()))
        return (base[mask].sort_values(sort_cols, ascending=ascending)
                .head(top_n).reset_index(drop=True))

    boards = {
        "vol_squeeze": _board(
            (base["HV20百分位"] <= 10) & (base["波動擴張比HV5/HV60"] <= 0.7),
            ["HV20百分位"], [True]),
        "vol_expansion": _board(
            base["波動擴張比HV5/HV60"] >= 1.8,
            ["波動擴張比HV5/HV60"], [False]),
        "high_atr": _board(
            base["ATR14%"] >= 5,
            ["ATR14%"], [False]),
        "vol_calm_uptrend": _board(
            (base["HV20百分位"] <= 30) & (base["相對MA60%"] > 0)
            & (base["近20日報酬%"] > 0),
            ["HV20百分位"], [True]),
    }
    return {"as_of": as_of, "eligible": eligible, "computable": len(base),
            "excluded_invalid_price": invalid,
            "excluded_anomaly_unadjusted": anomaly,
            "anomaly_tickers": anomaly_tickers,
            "excluded_nonrep": excluded, "boards": boards,
            "counts": dict(zip(boards, totals))}


def scan_volatility_boards(db_path=None, top_n=20):
    from engines.price_tail_loader import load_price_tail, filter_non_etf
    prices, names, etf = load_price_tail(db_path)
    return build_volatility_boards(
        filter_non_etf(prices, etf), names=names, top_n=top_n)
