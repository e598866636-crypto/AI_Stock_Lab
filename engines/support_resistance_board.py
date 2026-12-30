# -*- coding: utf-8 -*-
"""支撐壓力距離・52週位置榜（v2.11.6）。

概念借鏡公開工具支撐/壓力與52週高低位置使用方式，原創實作。
只用本機快取調整後收盤K；壓力=近120根最高收盤、支撐=近120根
最低收盤（不含今日，避免今日即極值時距離恆為0）；52週位置=
(收盤-近250根最低收盤)/(最高-最低)*100，根數不足250者以實際
根數計並列「視窗根數」明示。條件逐項列示、不合成新分數；
位置為狀態描述，非買賣建議，突破/跌破需量能與次日確認。
"""
LOGIC_VERSION = 119  # v2.11.8 未調整/異常列偵測排除

# 台股單日漲跌幅上限 10%（含跳動單位進位約 10.x%）；調整後收盤
# 出現單日 |漲跌| > 11% 代表歷史未調整（減資/分割/除權未回溯）
# 或異常列（如 8084 距壓力 880%），支撐/壓力/52週位置全失真，排除。
MAX_DAILY_MOVE_PCT = 11.0

BOARDS = ("near_resistance", "near_support",
          "high_52w_position", "low_52w_position")


def build_support_resistance_boards(prices, names=None, min_bars=120,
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
        if c[-1] <= 0 or c[-2] <= 0:
            invalid += 1
            continue
        win_all = c[-250:]
        prev = win_all[:-1]
        if len(prev) and (prev > 0).all():
            moves = abs(win_all[1:] / prev - 1) * 100
            if len(moves) and float(moves.max()) > MAX_DAILY_MOVE_PCT:
                anomaly += 1
                anomaly_tickers.append(str(ticker))
                continue
        prior120 = c[-121:-1] if len(c) >= 121 else c[:-1]
        resistance = float(prior120.max())
        support = float(prior120.min())
        win = c[-250:]
        hi, lo = float(win.max()), float(win.min())
        position = ((c[-1] - lo) / (hi - lo) * 100) if hi > lo else None
        v = (grp["volume"].fillna(0).to_numpy(dtype=float)
             if "volume" in grp.columns else None)
        vol_ratio = None
        if v is not None and len(v) > 21 and v[-21:-1].mean() > 0:
            vol_ratio = float(v[-1] / v[-21:-1].mean())
        ma20 = float(c[-20:].mean())
        rows.append({
            "代號": str(ticker), "名稱": names.get(str(ticker), ""),
            "收盤": round(float(c[-1]), 2),
            "漲跌%（對前收）": round(float((c[-1] / c[-2] - 1) * 100), 2),
            "近120根壓力（最高收盤）": round(resistance, 2),
            "距壓力%": round(float((resistance / c[-1] - 1) * 100), 2),
            "近120根支撐（最低收盤）": round(support, 2),
            "距支撐%": round(float((c[-1] / support - 1) * 100), 2)
            if support > 0 else None,
            "52週位置%": round(float(position), 1)
            if position is not None else None,
            "視窗根數": int(len(win)),
            "量比20日": round(vol_ratio, 2) if vol_ratio is not None else None,
            "相對MA20%": round(float((c[-1] / ma20 - 1) * 100), 2),
            "日期": as_of,
        })
    if not rows:
        empty.update({"as_of": as_of, "eligible": eligible,
                      "excluded_invalid_price": invalid,
                      "excluded_anomaly_unadjusted": anomaly,
                      "anomaly_tickers": anomaly_tickers[:20],
                      "excluded_nonrep": excluded})
        return empty
    base = pd.DataFrame(rows)
    totals = []

    def _board(mask, sort_cols, ascending):
        totals.append(int(mask.sum()))
        return (base[mask].sort_values(sort_cols, ascending=ascending)
                .head(top_n).reset_index(drop=True))

    boards = {
        # 逼近壓力：距壓力0~3%（已突破者距壓力為負，不入此榜）
        "near_resistance": _board(
            (base["距壓力%"] >= 0) & (base["距壓力%"] <= 3),
            ["距壓力%", "量比20日"], [True, False]),
        "near_support": _board(
            (base["距支撐%"] >= 0) & (base["距支撐%"] <= 3),
            ["距支撐%", "量比20日"], [True, False]),
        "high_52w_position": _board(
            base["52週位置%"] >= 90,
            ["52週位置%", "量比20日"], [False, False]),
        "low_52w_position": _board(
            base["52週位置%"] <= 10,
            ["52週位置%", "量比20日"], [True, False]),
    }
    return {"as_of": as_of, "eligible": eligible, "computable": len(base),
            "excluded_invalid_price": invalid,
            "excluded_anomaly_unadjusted": anomaly,
            "anomaly_tickers": anomaly_tickers[:20],
            "excluded_nonrep": excluded, "boards": boards,
            "counts": dict(zip(boards, totals))}


def scan_support_resistance_boards(db_path=None, top_n=20):
    from engines.price_tail_loader import load_price_tail, filter_non_etf
    prices, names, etf = load_price_tail(db_path)
    return build_support_resistance_boards(
        filter_non_etf(prices, etf), names=names, top_n=top_n)
