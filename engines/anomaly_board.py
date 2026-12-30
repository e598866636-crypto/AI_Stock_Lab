# -*- coding: utf-8 -*-
"""異常榜單（v2.9.94）：概念借鏡 TradingView Hotlists，公開功能使用方式
吸收、原創實作。只用本機快取日K計算 52 週新高/新低、相對成交量、
跳空缺口榜；最新日非榜單代表日（眾數日）的股票排除並計數明示，
不把舊資料冒充今日異常。狀態描述，非買賣建議。"""
LOGIC_VERSION = 123  # v2.11.8


def build_anomaly_board(prices, names=None, min_bars=120, top_n=20):
    """prices: DataFrame(ticker,date,open,high,low,close,volume)。
    回傳 dict：as_of、eligible、excluded_stale、boards{new_high,new_low,
    rel_volume,gap_up,gap_down}（DataFrame）。"""
    import pandas as pd
    names = names or {}
    empty = {"as_of": None, "eligible": 0, "excluded_stale": 0,
             "excluded_anomaly_unadjusted": 0, "anomaly_tickers": [],
             "boards": {k: pd.DataFrame() for k in
                        ("new_high", "new_low", "rel_volume", "gap_up", "gap_down")},
             "counts": {k: 0 for k in
                        ("new_high", "new_low", "rel_volume", "gap_up", "gap_down")}}
    if prices is None or len(prices) == 0:
        return empty
    df = prices.copy()
    df["date"] = df["date"].astype(str).str[:10]
    for c in ("open", "high", "low", "close", "volume"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["close"]).sort_values(["ticker", "date"])
    latest = df.groupby("ticker")["date"].max()
    from engines.representative_date import modal_date
    as_of, _ = modal_date(latest)  # 眾數日=代表日（全站統一口徑）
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
        last, prev = grp.iloc[-1], grp.iloc[-2]
        prior = grp.iloc[-253:-1]  # 前 252 根（不含今日）
        hi52, lo52 = float(prior["high"].max()), float(prior["low"].min())
        vol = grp["volume"]
        prior_vol20 = vol.iloc[-21:-1].mean()
        rel_vol = (float(last["volume"]) / float(prior_vol20)
                   if prior_vol20 and prior_vol20 > 0 and pd.notna(last["volume"]) else None)
        rows.append({
            "代號": str(ticker), "名稱": names.get(str(ticker), ""),
            "收盤": round(float(last["close"]), 2),
            "漲跌%": round((float(last["close"]) / float(prev["close"]) - 1) * 100, 2),
            "跳空%": (round((float(last["open"]) / float(prev["close"]) - 1) * 100, 2)
                      if pd.notna(last["open"]) else None),
            "相對量": round(rel_vol, 2) if rel_vol is not None else None,
            "距52週高%": round((float(last["close"]) / hi52 - 1) * 100, 2) if hi52 > 0 else None,
            "距52週低%": round((float(last["close"]) / lo52 - 1) * 100, 2) if lo52 > 0 else None,
            "_new_high": float(last["close"]) >= hi52,
            "_new_low": float(last["close"]) <= lo52,
            "日期": as_of,
        })
    if not rows:
        empty.update({"as_of": as_of, "eligible": anomaly, "computable": 0,
                      "excluded_stale": excluded,
                      "excluded_anomaly_unadjusted": anomaly,
                      "anomaly_tickers": anomaly_tickers})
        return empty
    base = pd.DataFrame(rows)
    _totals = []

    def _board(mask, sort_col, ascending=False):
        _sub = base[mask]
        _totals.append(len(_sub))
        out = _sub.sort_values(sort_col, ascending=ascending).head(top_n)
        return out.drop(columns=["_new_high", "_new_low"]).reset_index(drop=True)
    boards = {
        "new_high": _board(base["_new_high"], "漲跌%"),
        "new_low": _board(base["_new_low"], "漲跌%", ascending=True),
        "rel_volume": _board(base["相對量"].fillna(0) >= 2, "相對量"),
        "gap_up": _board(base["跳空%"].fillna(0) >= 3, "跳空%"),
        "gap_down": _board(base["跳空%"].fillna(0) <= -3, "跳空%", ascending=True),
    }
    return {"as_of": as_of, "eligible": len(base) + anomaly, "computable": len(base),
            "excluded_anomaly_unadjusted": anomaly,
            "anomaly_tickers": anomaly_tickers,
            "excluded_stale": excluded, "boards": boards,
            "counts": dict(zip(boards, _totals))}


def scan_anomaly_board(db_path=None, top_n=20):
    """由本機 DB 快取尾端計算異常榜單（共用 loader，v2.10.3）。"""
    from engines.price_tail_loader import load_price_tail, filter_non_etf
    prices, names, etf = load_price_tail(db_path)
    return build_anomaly_board(filter_non_etf(prices, etf),
                               names=names, top_n=top_n)
