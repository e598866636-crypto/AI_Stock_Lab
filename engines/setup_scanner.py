# -*- coding: utf-8 -*-
"""型態掃描（v2.10.2）：概念借鏡公開選股工具的 VCP/波動收縮、
Pocket Pivot、量縮回檔、樞紐突破使用方式，原創實作。只用本機
快取日K，條件逐項列示、不合成新分數；最新日非代表日（眾數日）者排除並
計數明示。狀態描述，非買賣建議。"""
LOGIC_VERSION = 125  # v2.11.8

BOARDS = ("volatility_contraction", "pocket_pivot",
          "quiet_pullback", "pivot_breakout")


def build_setup_boards(prices, names=None, min_bars=120, top_n=20):
    """prices: DataFrame(ticker,date,open,high,low,close,volume)。
    回傳 dict：as_of、eligible、excluded_stale、boards{...}。"""
    import pandas as pd
    names = names or {}
    empty = {"as_of": None, "eligible": 0, "excluded_stale": 0,
             "excluded_anomaly_unadjusted": 0, "anomaly_tickers": [],
             "boards": {k: pd.DataFrame() for k in BOARDS},
             "counts": {k: 0 for k in BOARDS}}
    if prices is None or len(prices) == 0:
        return empty
    df = prices.copy()
    df["date"] = df["date"].astype(str).str[:10]
    for c in ("open", "high", "low", "close", "volume"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["close"]).sort_values(["ticker", "date"])
    if df.empty:
        return empty
    latest = df.groupby("ticker")["date"].max()
    from engines.representative_date import modal_date
    as_of, _ = modal_date(latest)
    rows, excluded = [], 0
    anomaly, anomaly_tickers = 0, []
    for ticker, grp in df.groupby("ticker"):
        if str(ticker).startswith("^") or len(grp) < min_bars:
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
        close, vol = grp["close"], grp["volume"]
        last, prev = grp.iloc[-1], grp.iloc[-2]
        c = float(last["close"])
        ma10 = float(close.iloc[-10:].mean())
        ma20 = float(close.iloc[-20:].mean())
        ma50 = float(close.iloc[-50:].mean())
        ma60 = float(close.iloc[-60:].mean())
        hi52 = float(grp["high"].iloc[-253:-1].max())
        dist_hi = (c / hi52 - 1) * 100 if hi52 > 0 else None
        rng = (grp["high"] - grp["low"]) / close.replace(0, pd.NA)
        range10 = float(rng.iloc[-10:].mean())
        range_prior40 = float(rng.iloc[-50:-10].mean())
        range_ratio = range10 / range_prior40 if range_prior40 > 0 else None
        vol10 = float(vol.iloc[-10:].mean())
        vol_prior40 = float(vol.iloc[-50:-10].mean())
        vol_ratio = vol10 / vol_prior40 if vol_prior40 > 0 else None
        prior_vol20 = float(vol.iloc[-21:-1].mean())
        rel_vol = (float(last["volume"]) / prior_vol20
                   if prior_vol20 > 0 and pd.notna(last["volume"]) else None)
        # Pocket Pivot：上漲日量 > 前10日所有下跌日最大量
        prior10 = grp.iloc[-11:-1]
        down_vol = prior10.loc[prior10["close"] < prior10["close"].shift(1)
                               .fillna(prior10["open"]), "volume"]
        max_down_vol = float(down_vol.max()) if len(down_vol) else None
        pocket = bool(c > float(prev["close"]) and max_down_vol
                      and pd.notna(last["volume"])
                      and float(last["volume"]) > max_down_vol
                      and c > ma10 and c > ma50)
        pivot20 = float(grp["high"].iloc[-21:-1].max())
        rows.append({
            "代號": str(ticker), "名稱": names.get(str(ticker), ""),
            "收盤": round(c, 2),
            "漲跌%": round((c / float(prev["close"]) - 1) * 100, 2),
            "距52週高%": round(dist_hi, 2) if dist_hi is not None else None,
            "振幅比(10/前40)": round(range_ratio, 2) if range_ratio else None,
            "量比(10/前40)": round(vol_ratio, 2) if vol_ratio else None,
            "相對量": round(rel_vol, 2) if rel_vol is not None else None,
            "距MA20%": round((c / ma20 - 1) * 100, 2),
            "樞紐價(20日高)": round(pivot20, 2),
            "日期": as_of,
            "_vc": bool(dist_hi is not None and dist_hi >= -15
                        and range_ratio and range_ratio <= 0.75
                        and vol_ratio and vol_ratio < 1.0
                        and c > ma50 and ma10 > ma20),
            "_pp": pocket,
            "_qp": bool(c > ma60 and abs(c / ma20 - 1) <= 0.03
                        and vol_ratio and vol_ratio <= 0.7),
            "_pb": bool(c > pivot20 and rel_vol and rel_vol >= 1.5),
        })
    if not rows:
        empty.update({"as_of": as_of, "eligible": anomaly, "computable": 0,
                      "excluded_stale": excluded,
                      "excluded_anomaly_unadjusted": anomaly,
                      "anomaly_tickers": anomaly_tickers})
        return empty
    base = pd.DataFrame(rows)
    flags = ["_vc", "_pp", "_qp", "_pb"]

    _totals = []

    def _board(flag, sort_col, ascending=True):
        _totals.append(int(base[flag].sum()))
        out = base[base[flag]].sort_values(sort_col, ascending=ascending)
        return out.drop(columns=flags).head(top_n).reset_index(drop=True)

    boards = {
        "volatility_contraction": _board("_vc", "距52週高%", False),
        "pocket_pivot": _board("_pp", "相對量", False),
        "quiet_pullback": _board("_qp", "量比(10/前40)"),
        "pivot_breakout": _board("_pb", "相對量", False),
    }
    return {"as_of": as_of, "eligible": len(base) + anomaly, "computable": len(base),
            "excluded_anomaly_unadjusted": anomaly,
            "anomaly_tickers": anomaly_tickers,
            "excluded_stale": excluded, "boards": boards,
            "counts": dict(zip(boards, _totals))}


def scan_setup_boards(db_path=None, top_n=20):
    """由本機 DB 快取尾端計算型態掃描（共用 loader，v2.10.3）。"""
    from engines.price_tail_loader import load_price_tail, filter_non_etf
    prices, names, etf = load_price_tail(db_path)
    return build_setup_boards(filter_non_etf(prices, etf),
                              names=names, top_n=top_n)
