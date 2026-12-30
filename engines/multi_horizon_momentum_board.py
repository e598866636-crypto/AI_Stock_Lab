# -*- coding: utf-8 -*-
"""多週期動能一致性・趨勢效率榜（v2.12.1）。

概念借鏡公開工具多時間框架動能與 Kaufman 趨勢效率比使用方式，
原創實作。只用本機快取調整後收盤K：近5/20/60/120日報酬同向
判定多週期一致；短強長弱/短弱長強為週期背離；趨勢效率比
ER20=|20日淨變動|/20日每日|變動|總和（0~1，越高路徑越直，
非預測分數）。條件逐項列示、不合成新分數；狀態描述非買賣建議。
異常列排除同九榜共用口徑（engines.anomaly_filter）。
"""
LOGIC_VERSION = 126  # v2.12.1 多週期動能一致性/趨勢效率榜
BOARDS = ("all_horizon_up", "all_horizon_down",
          "short_strong_long_weak", "trend_efficiency")


def build_multi_horizon_boards(prices, names=None, min_bars=120,
                               top_n=20):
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
    for c in ("close", "volume"):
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
        if c[-1] <= 0 or c[-2] <= 0 or (c[-250:] <= 0).any():
            invalid += 1
            continue
        from engines.anomaly_filter import anomaly_reason as _anom
        if _anom(c.tolist(),
                 grp["volume"].tolist() if "volume" in grp.columns else None):
            anomaly += 1
            anomaly_tickers.append(str(ticker))
            continue

        def _ret(n):
            return (float((c[-1] / c[-1 - n] - 1) * 100)
                    if len(c) > n else None)

        r5, r20, r60, r120 = _ret(5), _ret(20), _ret(60), _ret(120)
        path = float(abs(c[-20:] - c[-21:-1]).sum()) if len(c) > 20 else 0.0
        er20 = (abs(float(c[-1] - c[-21])) / path) if path > 0 else None
        v = (grp["volume"].fillna(0).to_numpy(dtype=float)
             if "volume" in grp.columns else None)
        vol_ratio = None
        if v is not None and len(v) > 21 and v[-21:-1].mean() > 0:
            vol_ratio = float(v[-1] / v[-21:-1].mean())
        ma60 = float(c[-60:].mean())
        rows.append({
            "代號": str(ticker), "名稱": names.get(str(ticker), ""),
            "收盤": round(float(c[-1]), 2),
            "漲跌%（對前收）": round(float((c[-1] / c[-2] - 1) * 100), 2),
            "近5日報酬%": round(r5, 2) if r5 is not None else None,
            "近20日報酬%": round(r20, 2) if r20 is not None else None,
            "近60日報酬%": round(r60, 2) if r60 is not None else None,
            "近120日報酬%": round(r120, 2) if r120 is not None else None,
            "趨勢效率比ER20": round(er20, 3) if er20 is not None else None,
            "量比20日": round(vol_ratio, 2) if vol_ratio is not None else None,
            "相對MA60%": round(float((c[-1] / ma60 - 1) * 100), 2),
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

    rets = ["近5日報酬%", "近20日報酬%", "近60日報酬%", "近120日報酬%"]
    boards = {
        # 全週期同向多頭：5/20/60/120日報酬皆>0
        "all_horizon_up": _board(
            (base[rets] > 0).all(axis=1),
            ["近60日報酬%", "量比20日"], [False, False]),
        # 全週期同向空頭：四週期皆<0
        "all_horizon_down": _board(
            (base[rets] < 0).all(axis=1),
            ["近60日報酬%", "量比20日"], [True, False]),
        # 短強長弱背離：近5日>3%但近60日<0（反彈或轉折未確認）
        "short_strong_long_weak": _board(
            (base["近5日報酬%"] > 3) & (base["近60日報酬%"] < 0),
            ["近5日報酬%", "量比20日"], [False, False]),
        # 趨勢效率領先：ER20≥0.5且近20日報酬>0（路徑直、非鋸齒）
        "trend_efficiency": _board(
            (base["趨勢效率比ER20"] >= 0.5) & (base["近20日報酬%"] > 0),
            ["趨勢效率比ER20", "近20日報酬%"], [False, False]),
    }
    return {"as_of": as_of, "eligible": eligible, "computable": len(base),
            "excluded_invalid_price": invalid,
            "excluded_anomaly_unadjusted": anomaly,
            "anomaly_tickers": anomaly_tickers,
            "excluded_nonrep": excluded, "boards": boards,
            "counts": dict(zip(boards, totals))}


def scan_multi_horizon_boards(db_path=None, top_n=20):
    from engines.price_tail_loader import load_price_tail, filter_non_etf
    prices, names, etf = load_price_tail(db_path)
    return build_multi_horizon_boards(
        filter_non_etf(prices, etf), names=names, top_n=top_n)
