# -*- coding: utf-8 -*-
"""連漲連跌・乖離極端・量價背離榜（v2.10.6）。

概念借鏡公開工具連續漲跌天數、乖離率與量價背離使用方式，原創實作。
只用本機快取日K；最新日非代表日（眾數日）者排除並計數。
條件逐項列示、不合成新分數；狀態描述，非買賣建議。
"""
LOGIC_VERSION = 123  # v2.11.8

BOARDS = ("up_streak", "down_streak", "deviation_extreme",
          "price_volume_divergence")


def _streak(close):
    """回傳 (方向, 連續天數, 累計漲跌%)；平盤中斷連續。"""
    if len(close) < 2:
        return 0, 0, 0.0
    direction = 0
    days = 0
    for i in range(len(close) - 1, 0, -1):
        diff = close[i] - close[i - 1]
        sign = 1 if diff > 0 else (-1 if diff < 0 else 0)
        if sign == 0:
            break
        if direction == 0:
            direction = sign
        if sign != direction:
            break
        days += 1
    if days == 0 or close[-1 - days] <= 0:
        return direction, days, 0.0
    cum = (close[-1] / close[-1 - days] - 1) * 100
    return direction, days, round(float(cum), 2)


def build_momentum_streak_boards(prices, names=None, min_bars=120,
                                 top_n=20):
    """prices 為個股日K（已排除 ETF/指數）。"""
    import pandas as pd
    names = names or {}
    empty = {"as_of": None, "eligible": 0, "excluded_nonrep": 0,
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
        close = grp["close"].to_numpy(dtype=float)
        high = grp["high"].fillna(grp["close"]).to_numpy(dtype=float)
        low = grp["low"].fillna(grp["close"]).to_numpy(dtype=float)
        vol = grp["volume"].fillna(0).to_numpy(dtype=float)
        direction, days, cum = _streak(close)
        ma20 = float(close[-20:].mean())
        ma60 = float(close[-60:].mean())
        dev20 = (close[-1] / ma20 - 1) * 100 if ma20 > 0 else None
        dev60 = (close[-1] / ma60 - 1) * 100 if ma60 > 0 else None
        # 量價背離：20日新高但量低於20日均量0.8倍（價漲量縮），
        # 或20日新低但量低於0.8倍（價跌量縮、賣壓趨緩觀察）。
        hi20 = float(high[-21:-1].max()) if len(high) > 21 else float(high.max())
        lo20 = float(low[-21:-1].min()) if len(low) > 21 else float(low.min())
        vol_ma20 = float(vol[-20:].mean())
        vol_ratio = float(vol[-1] / vol_ma20) if vol_ma20 > 0 else None
        new_hi = bool(close[-1] >= hi20)
        new_lo = bool(close[-1] <= lo20)
        divergence = ""
        if new_hi and vol_ratio is not None and vol_ratio <= 0.8:
            divergence = "20日新高量縮"
        elif new_lo and vol_ratio is not None and vol_ratio <= 0.8:
            divergence = "20日新低量縮"
        rows.append({
            "代號": str(ticker), "名稱": names.get(str(ticker), ""),
            "收盤": round(float(close[-1]), 2),
            "連續天數": days, "連續累計%": cum,
            "乖離MA20%": round(dev20, 2) if dev20 is not None else None,
            "乖離MA60%": round(dev60, 2) if dev60 is not None else None,
            "量比20日": round(vol_ratio, 2) if vol_ratio is not None else None,
            "背離型態": divergence,
            "日期": as_of,
            "_dir": direction,
            "_dev_abs": abs(dev60) if dev60 is not None else 0.0,
        })
    if not rows:
        empty.update({"as_of": as_of, "eligible": anomaly, "computable": 0,
                      "excluded_nonrep": excluded,
                      "excluded_anomaly_unadjusted": anomaly,
                      "anomaly_tickers": anomaly_tickers})
        return empty
    base = pd.DataFrame(rows)
    flags = ["_dir", "_dev_abs"]

    _totals = []

    def _board(mask, sort_cols, ascending=False):
        _totals.append(int(mask.sum()))
        out = base[mask].sort_values(sort_cols, ascending=ascending)
        return out.drop(columns=flags).head(top_n).reset_index(drop=True)

    boards = {
        "up_streak": _board((base["_dir"] > 0) & (base["連續天數"] >= 3),
                            ["連續天數", "連續累計%"], [False, False]),
        "down_streak": _board((base["_dir"] < 0) & (base["連續天數"] >= 3),
                              ["連續天數", "連續累計%"], [False, True]),
        "deviation_extreme": _board(base["_dev_abs"] >= 15,
                                    "_dev_abs", False),
        "price_volume_divergence": _board(base["背離型態"] != "",
                                          "量比20日", True),
    }
    return {"as_of": as_of, "eligible": len(base) + anomaly, "computable": len(base),
            "excluded_anomaly_unadjusted": anomaly,
            "anomaly_tickers": anomaly_tickers,
            "excluded_nonrep": excluded, "boards": boards,
            "counts": dict(zip(boards, _totals))}


def scan_momentum_streak_boards(db_path=None, top_n=20):
    """由本機 DB 快取尾端計算（共用 loader）。"""
    from engines.price_tail_loader import load_price_tail, filter_non_etf
    prices, names, etf = load_price_tail(db_path)
    return build_momentum_streak_boards(
        filter_non_etf(prices, etf), names=names, top_n=top_n)
