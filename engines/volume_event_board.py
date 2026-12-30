# -*- coding: utf-8 -*-
"""爆量長紅長黑・連續量增榜（v2.11.3）。

概念借鏡公開工具量價事件使用方式，原創實作。只用本機快取日K；
最新日非代表日（眾數日）者排除並計數。條件逐項列示、不合成
新分數；狀態描述，非買賣建議。
"""
LOGIC_VERSION = 121  # v2.11.8

BOARDS = ("volume_long_red", "volume_long_black", "rising_volume_up",
          "rising_volume_down")


def build_volume_event_boards(prices, names=None, min_bars=120, top_n=20):
    import pandas as pd
    names = names or {}
    empty = {"as_of": None, "eligible": 0, "computable": 0,
             "excluded_incomplete_ohlc": 0, "excluded_invalid_price": 0,
             "excluded_nonrep": 0,
             "excluded_anomaly_unadjusted": 0, "anomaly_tickers": [],
             "boards": {k: pd.DataFrame() for k in BOARDS},
             "counts": {k: 0 for k in BOARDS}}
    if prices is None or len(prices) == 0:
        return empty
    df = prices.copy()
    df["date"] = df["date"].astype(str).str[:10]
    for c in ("open", "high", "low", "close", "volume"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    # 母體口徑與其他榜一致：收盤K≥min_bars；開盤缺漏另計不可算
    df = df.dropna(subset=["close"]).sort_values(["ticker", "date"])
    if df.empty:
        return empty
    latest = df.groupby("ticker")["date"].max()
    from engines.representative_date import modal_date
    as_of, _ = modal_date(latest)
    rows, excluded, eligible, incomplete = [], 0, 0, 0
    invalid_price = 0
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
        if grp["open"].iloc[-2:].isna().any():
            incomplete += 1
            continue
        o = grp["open"].to_numpy(dtype=float)
        h = grp["high"].fillna(grp["close"]).to_numpy(dtype=float)
        lo = grp["low"].fillna(grp["close"]).to_numpy(dtype=float)
        c = grp["close"].to_numpy(dtype=float)
        v = grp["volume"].fillna(0).to_numpy(dtype=float)
        if c[-2] <= 0 or o[-1] <= 0:
            invalid_price += 1  # v2.11.6 差額對帳：計入母體須計排除
            continue
        chg = (c[-1] / c[-2] - 1) * 100
        body = (c[-1] - o[-1]) / o[-1] * 100
        rng = h[-1] - lo[-1]
        body_ratio = abs(c[-1] - o[-1]) / rng if rng > 0 else 0.0
        vol_ma20 = float(v[-21:-1].mean()) if len(v) > 21 else float(v[:-1].mean())
        vol_ratio = float(v[-1] / vol_ma20) if vol_ma20 > 0 else None
        # 連續量增：近3日量逐日遞增且末日量比>=1.2
        rising_vol = bool(len(v) >= 4 and v[-1] > v[-2] > v[-3]
                          and vol_ratio is not None and vol_ratio >= 1.2)
        cum3 = (c[-1] / c[-4] - 1) * 100 if len(c) >= 4 and c[-4] > 0 else 0.0
        gap = (o[-1] / c[-2] - 1) * 100
        rows.append({
            "代號": str(ticker), "名稱": names.get(str(ticker), ""),
            "前收": round(float(c[-2]), 2), "開盤": round(float(o[-1]), 2),
            "收盤": round(float(c[-1]), 2),
            # 漲跌以前收為基準、實體以開盤為基準，跳空時方向可相反
            # （如跳空低開後拉出長紅實體，漲跌仍可為負），分欄明示。
            "漲跌%（對前收）": round(float(chg), 2),
            "漲跌方向": "上漲" if chg > 0 else ("下跌" if chg < 0 else "平盤"),
            "跳空%（開盤對前收）": round(float(gap), 2),
            "實體%（收盤對開盤）": round(float(body), 2),
            "實體方向": "紅實體" if body > 0 else ("黑實體" if body < 0 else "十字"),
            "實體佔振幅%": round(float(body_ratio * 100), 1),
            "量比20日": round(vol_ratio, 2) if vol_ratio is not None else None,
            "近3日累計%": round(float(cum3), 2), "日期": as_of,
            "_rising": rising_vol,
        })
    if not rows:
        empty.update({"as_of": as_of, "eligible": eligible,
                      "excluded_incomplete_ohlc": incomplete,
                      "excluded_invalid_price": invalid_price,
                      "excluded_nonrep": excluded,
                      "excluded_anomaly_unadjusted": anomaly,
                      "anomaly_tickers": anomaly_tickers})
        return empty
    base = pd.DataFrame(rows)

    _totals = []

    def _board(mask, sort_cols, ascending=False):
        _totals.append(int(mask.sum()))
        out = base[mask].sort_values(sort_cols, ascending=ascending)
        return out.drop(columns=["_rising"]).head(top_n).reset_index(drop=True)

    vr = base["量比20日"].fillna(0)
    boards = {
        # 爆量長紅：量比>=2、紅實體>=3%（收盤對開盤）、實體佔振幅>=60%；
        # 不以漲跌%（對前收）篩選，跳空低開拉紅者漲跌可為負，欄位分開列示
        "volume_long_red": _board(
            (vr >= 2) & (base["實體%（收盤對開盤）"] >= 3) & (base["實體佔振幅%"] >= 60),
            ["量比20日", "實體%（收盤對開盤）"], [False, False]),
        "volume_long_black": _board(
            (vr >= 2) & (base["實體%（收盤對開盤）"] <= -3) & (base["實體佔振幅%"] >= 60),
            ["量比20日", "實體%（收盤對開盤）"], [False, True]),
        "rising_volume_up": _board(
            base["_rising"] & (base["近3日累計%"] > 0),
            ["近3日累計%", "量比20日"], [False, False]),
        "rising_volume_down": _board(
            base["_rising"] & (base["近3日累計%"] < 0),
            ["近3日累計%", "量比20日"], [True, False]),
    }
    return {"as_of": as_of, "eligible": eligible, "computable": len(base),
            "excluded_incomplete_ohlc": incomplete,
            "excluded_invalid_price": invalid_price,
            "excluded_nonrep": excluded,
            "excluded_anomaly_unadjusted": anomaly,
            "anomaly_tickers": anomaly_tickers, "boards": boards,
            "counts": dict(zip(boards, _totals))}


def scan_volume_event_boards(db_path=None, top_n=20):
    from engines.price_tail_loader import load_price_tail, filter_non_etf
    prices, names, etf = load_price_tail(db_path)
    return build_volume_event_boards(
        filter_non_etf(prices, etf), names=names, top_n=top_n)
