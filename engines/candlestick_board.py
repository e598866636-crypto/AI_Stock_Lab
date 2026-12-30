# -*- coding: utf-8 -*-
"""K線型態榜：吞噬・長影線・十字星（v2.11.3）。

概念借鏡公開工具 K 線型態使用方式（實體/影線比例、吞噬組合、
量能與均線位置驗證），原創實作。只用本機快取日K（調整後口徑）；
最新日非代表日（眾數日）者排除並計數。條件逐項列示、不合成
新分數；型態為狀態描述，非買賣建議，單根/單日型態需次日確認。
"""
LOGIC_VERSION = 120  # v2.11.8

BOARDS = ("bullish_engulfing", "bearish_engulfing", "long_lower_shadow",
          "long_upper_shadow", "doji")


def build_candlestick_boards(prices, names=None, min_bars=120, top_n=20):
    import pandas as pd
    names = names or {}
    empty = {"as_of": None, "eligible": 0, "computable": 0,
             "excluded_incomplete_ohlc": 0, "excluded_invalid_price": 0,
             "excluded_flat_range": 0, "excluded_nonrep": 0,
             "excluded_anomaly_unadjusted": 0, "anomaly_tickers": [],
             "boards": {k: pd.DataFrame() for k in BOARDS},
             "counts": {k: 0 for k in BOARDS}}
    if prices is None or len(prices) == 0:
        return empty
    df = prices.copy()
    df["date"] = df["date"].astype(str).str[:10]
    for c in ("open", "high", "low", "close", "volume"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    # 母體口徑與其他榜一致：收盤K≥min_bars；OHLC完整性另計可算子集
    df = df.dropna(subset=["close"]).sort_values(
        ["ticker", "date"])
    if df.empty:
        return empty
    latest = df.groupby("ticker")["date"].max()
    from engines.representative_date import modal_date
    as_of, _ = modal_date(latest)
    rows, excluded, eligible, incomplete = [], 0, 0, 0
    invalid_price = flat_range = 0
    anomaly, anomaly_tickers = 0, []
    for ticker, grp in df.groupby("ticker"):
        if len(grp) < min_bars:
            continue
        if str(grp["date"].iloc[-1]) != as_of:
            excluded += 1
            continue
        eligible += 1
        from engines.anomaly_filter import anomaly_reason as _anom
        if _anom(grp["close"].tolist(),
                 grp["volume"].tolist() if "volume" in grp.columns else None):
            anomaly += 1
            anomaly_tickers.append(str(ticker))
            continue
        # 型態需近2日OHLC完整；不完整者計入母體、列不可算排除
        if grp[["open", "high", "low"]].iloc[-2:].isna().any().any():
            incomplete += 1
            continue
        o = grp["open"].to_numpy(dtype=float)
        h = grp["high"].to_numpy(dtype=float)
        lo = grp["low"].to_numpy(dtype=float)
        c = grp["close"].to_numpy(dtype=float)
        v = grp["volume"].fillna(0).to_numpy(dtype=float)
        # 差額對帳（v2.11.6）：此類計入母體必須計排除原因，
        # 否則納入946/可算883/排除0差63無說明（多為無成交
        # 高低相等之平盤列）。eligible=computable+各排除原因。
        if c[-2] <= 0 or o[-1] <= 0:
            invalid_price += 1
            continue
        if h[-1] <= lo[-1]:
            flat_range += 1
            continue
        rng = h[-1] - lo[-1]
        body = abs(c[-1] - o[-1])
        upper = h[-1] - max(o[-1], c[-1])
        lower = min(o[-1], c[-1]) - lo[-1]
        vol_ma20 = float(v[-21:-1].mean()) if len(v) > 21 else float(v[:-1].mean())
        vol_ratio = float(v[-1] / vol_ma20) if vol_ma20 > 0 else None
        ma20 = float(c[-20:].mean())
        # 吞噬：今日實體完全包覆昨日實體且方向相反、今日實體≥1%
        bull_eng = bool(c[-2] < o[-2] and c[-1] > o[-1]
                        and o[-1] <= c[-2] and c[-1] >= o[-2]
                        and (c[-1] - o[-1]) / o[-1] >= 0.01)
        bear_eng = bool(c[-2] > o[-2] and c[-1] < o[-1]
                        and o[-1] >= c[-2] and c[-1] <= o[-2]
                        and (o[-1] - c[-1]) / o[-1] >= 0.01)
        rows.append({
            "代號": str(ticker), "名稱": names.get(str(ticker), ""),
            "收盤": round(float(c[-1]), 2),
            "漲跌%（對前收）": round(float((c[-1] / c[-2] - 1) * 100), 2),
            "實體佔振幅%": round(float(body / rng * 100), 1),
            "上影線佔振幅%": round(float(upper / rng * 100), 1),
            "下影線佔振幅%": round(float(lower / rng * 100), 1),
            "振幅%（對前收）": round(float(rng / c[-2] * 100), 2),
            "量比20日": round(vol_ratio, 2) if vol_ratio is not None else None,
            "相對MA20%": round(float((c[-1] / ma20 - 1) * 100), 2),
            "MA20位置": "MA20上" if c[-1] >= ma20 else "MA20下",
            "日期": as_of,
            "_bull": bull_eng, "_bear": bear_eng,
        })
    if not rows:
        empty.update({"as_of": as_of, "eligible": eligible,
                      "excluded_incomplete_ohlc": incomplete,
                      "excluded_invalid_price": invalid_price,
                      "excluded_flat_range": flat_range,
                      "excluded_nonrep": excluded,
                      "excluded_anomaly_unadjusted": anomaly,
                      "anomaly_tickers": anomaly_tickers})
        return empty
    base = pd.DataFrame(rows)

    _totals = []

    def _board(mask, sort_cols, ascending=False):
        _totals.append(int(mask.sum()))
        out = base[mask].sort_values(sort_cols, ascending=ascending)
        return out.drop(columns=["_bull", "_bear"]).head(top_n).reset_index(drop=True)

    vr = base["量比20日"].fillna(0)
    boards = {
        "bullish_engulfing": _board(base["_bull"],
                                    ["量比20日", "漲跌%（對前收）"], [False, False]),
        "bearish_engulfing": _board(base["_bear"],
                                    ["量比20日", "漲跌%（對前收）"], [False, True]),
        # 長下影：下影≥50%振幅、振幅≥2%（排除微幅K）、收盤在振幅上半部
        "long_lower_shadow": _board(
            (base["下影線佔振幅%"] >= 50) & (base["振幅%（對前收）"] >= 2)
            & (base["上影線佔振幅%"] <= 25),
            ["下影線佔振幅%", "量比20日"], [False, False]),
        "long_upper_shadow": _board(
            (base["上影線佔振幅%"] >= 50) & (base["振幅%（對前收）"] >= 2)
            & (base["下影線佔振幅%"] <= 25),
            ["上影線佔振幅%", "量比20日"], [False, False]),
        # 十字星：實體≤10%振幅且振幅≥1.5%，多空未定需次日確認
        "doji": _board(
            (base["實體佔振幅%"] <= 10) & (base["振幅%（對前收）"] >= 1.5),
            ["振幅%（對前收）", "量比20日"], [False, False]),
    }
    _ = vr
    return {"as_of": as_of, "eligible": eligible, "computable": len(base),
            "excluded_incomplete_ohlc": incomplete,
            "excluded_invalid_price": invalid_price,
            "excluded_flat_range": flat_range,
            "excluded_nonrep": excluded,
            "excluded_anomaly_unadjusted": anomaly,
            "anomaly_tickers": anomaly_tickers, "boards": boards,
            "counts": dict(zip(boards, _totals))}


def scan_candlestick_boards(db_path=None, top_n=20):
    from engines.price_tail_loader import load_price_tail, filter_non_etf
    prices, names, etf = load_price_tail(db_path)
    return build_candlestick_boards(
        filter_non_etf(prices, etf), names=names, top_n=top_n)
