# -*- coding: utf-8 -*-
"""未回補缺口・均線排列・均線糾結榜（v2.10.8）。

概念借鏡公開選股/技術分析工具的跳空缺口支撐壓力、均線多空排列與
均線糾結（變盤前兆觀察）使用方式，原創實作。只用本機快取日K
（auto_adjust 調整後口徑，除權息缺口已被調整、不等於原始成交缺口，
榜單明示）；最新日非代表日（眾數日）者排除並計數；條件逐項列示、
不合成新分數；狀態描述，非買賣建議。
"""
LOGIC_VERSION = 124  # v2.11.8

BOARDS = ("unfilled_gap_up", "unfilled_gap_down", "ma_bull_alignment",
          "ma_bear_alignment", "ma_convergence")

GAP_LOOKBACK = 60        # 只看近 60 根內的缺口（太舊參考性低）
GAP_MIN_PCT = 1.0        # 缺口寬度至少 1% 才列（濾掉微小跳空雜訊）
CONVERGENCE_MAX_PCT = 3.0  # MA5/10/20/60 最大差距 ≤ 收盤 3%


def _nearest_unfilled_gap(high, low, direction):
    """找近 GAP_LOOKBACK 根內最近一個未回補缺口。

    direction=+1 向上缺口：當日 low > 前日 high，缺口區間
    [前日 high, 當日 low]；其後任一日 low <= 前日 high 即回補。
    direction=-1 向下缺口：當日 high < 前日 low，區間
    [當日 high, 前日 low]；其後任一日 high >= 前日 low 即回補。
    回傳 (距今天數, 缺口下緣, 缺口上緣, 缺口寬度%) 或 None。
    """
    n = len(high)
    start = max(1, n - GAP_LOOKBACK)
    for i in range(n - 1, start - 1, -1):
        if direction > 0:
            lower, upper = float(high[i - 1]), float(low[i])
        else:
            lower, upper = float(high[i]), float(low[i - 1])
        if lower <= 0 or upper <= lower:
            continue
        width_pct = (upper / lower - 1) * 100
        if width_pct < GAP_MIN_PCT:
            continue
        if direction > 0:
            filled = any(float(low[j]) <= lower for j in range(i + 1, n))
        else:
            filled = any(float(high[j]) >= upper for j in range(i + 1, n))
        if not filled:
            return n - 1 - i, lower, upper, round(width_pct, 2)
    return None


def build_gap_ma_boards(prices, names=None, min_bars=120, top_n=20):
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
        last = float(close[-1])
        mas = {p: float(close[-p:].mean()) for p in (5, 10, 20, 60, 120)}
        ma60_prev = float(close[-80:-20].mean()) if len(close) >= 80 else None
        vol_ma20 = float(vol[-20:].mean())
        vol_ratio = float(vol[-1] / vol_ma20) if vol_ma20 > 0 else None
        ret60 = (last / float(close[-61]) - 1) * 100 if len(close) > 60 \
            and close[-61] > 0 else None
        gap_up = _nearest_unfilled_gap(high, low, +1)
        gap_down = _nearest_unfilled_gap(high, low, -1)
        spread_pct = ((max(mas[p] for p in (5, 10, 20, 60))
                       - min(mas[p] for p in (5, 10, 20, 60)))
                      / last * 100) if last > 0 else None
        row = {
            "代號": str(ticker), "名稱": names.get(str(ticker), ""),
            "收盤": round(last, 2),
            "MA5": round(mas[5], 2), "MA10": round(mas[10], 2),
            "MA20": round(mas[20], 2), "MA60": round(mas[60], 2),
            "MA120": round(mas[120], 2),
            "均線差距%": round(spread_pct, 2) if spread_pct is not None else None,
            "60日漲幅%": round(ret60, 2) if ret60 is not None else None,
            "量比20日": round(vol_ratio, 2) if vol_ratio is not None else None,
            "日期": as_of,
            "_bull": bool(last > mas[5] > mas[10] > mas[20] > mas[60]
                          > mas[120]
                          and ma60_prev is not None and mas[60] > ma60_prev),
            "_bear": bool(last < mas[5] < mas[10] < mas[20] < mas[60]
                          < mas[120]
                          and ma60_prev is not None and mas[60] < ma60_prev),
            "_spread": spread_pct if spread_pct is not None else 999.0,
        }
        for prefix, gap in (("up", gap_up), ("down", gap_down)):
            if gap is None:
                row[f"_{prefix}_days"] = None
                row[f"_{prefix}_lower"] = None
                row[f"_{prefix}_upper"] = None
                row[f"_{prefix}_width"] = None
                row[f"_{prefix}_dist"] = None
            else:
                days, lower, upper, width = gap
                # 距缺口近緣%：向上缺口看收盤距缺口上緣（支撐上緣），
                # 向下缺口看收盤距缺口下緣（壓力下緣）。
                edge = upper if prefix == "up" else lower
                row[f"_{prefix}_days"] = days
                row[f"_{prefix}_lower"] = round(lower, 2)
                row[f"_{prefix}_upper"] = round(upper, 2)
                row[f"_{prefix}_width"] = width
                row[f"_{prefix}_dist"] = round((last / edge - 1) * 100, 2) \
                    if edge > 0 else None
        rows.append(row)
    if not rows:
        empty.update({"as_of": as_of, "eligible": anomaly, "computable": 0,
                      "excluded_nonrep": excluded,
                      "excluded_anomaly_unadjusted": anomaly,
                      "anomaly_tickers": anomaly_tickers})
        return empty
    base = pd.DataFrame(rows)
    flags = [c for c in base.columns if c.startswith("_")]

    _totals = []

    def _gap_board(prefix):
        sub = base[base[f"_{prefix}_days"].notna()].copy()
        _totals.append(len(sub))
        sub = sub.sort_values(f"_{prefix}_dist",
                              ascending=(prefix == "up"))
        out = sub[["代號", "名稱", "收盤"]].copy()
        out["缺口下緣"] = sub[f"_{prefix}_lower"]
        out["缺口上緣"] = sub[f"_{prefix}_upper"]
        out["缺口寬度%"] = sub[f"_{prefix}_width"]
        out["形成距今交易日"] = sub[f"_{prefix}_days"].astype(int)
        out["收盤距缺口近緣%"] = sub[f"_{prefix}_dist"]
        out["量比20日"] = sub["量比20日"]
        out["日期"] = sub["日期"]
        return out.head(top_n).reset_index(drop=True)

    def _ma_board(mask, sort_col, ascending):
        _totals.append(int(mask.sum()))
        out = base[mask].sort_values(sort_col, ascending=ascending)
        cols = ["代號", "名稱", "收盤", "MA5", "MA10", "MA20", "MA60",
                "MA120", "均線差距%", "60日漲幅%", "量比20日", "日期"]
        return out[cols].head(top_n).reset_index(drop=True)

    boards = {
        "unfilled_gap_up": _gap_board("up"),
        "unfilled_gap_down": _gap_board("down"),
        "ma_bull_alignment": _ma_board(base["_bull"], "60日漲幅%", False),
        "ma_bear_alignment": _ma_board(base["_bear"], "60日漲幅%", True),
        "ma_convergence": _ma_board(base["_spread"] <= CONVERGENCE_MAX_PCT,
                                    "_spread", True),
    }
    return {"as_of": as_of, "eligible": len(base) + anomaly, "computable": len(base),
            "excluded_anomaly_unadjusted": anomaly,
            "anomaly_tickers": anomaly_tickers,
            "excluded_nonrep": excluded, "boards": boards,
            "counts": dict(zip(boards, _totals))}


def scan_gap_ma_boards(db_path=None, top_n=20):
    """由本機 DB 快取尾端計算（共用 loader）。"""
    from engines.price_tail_loader import load_price_tail, filter_non_etf
    prices, names, etf = load_price_tail(db_path)
    return build_gap_ma_boards(filter_non_etf(prices, etf),
                               names=names, top_n=top_n)
