# -*- coding: utf-8 -*-
"""回撤修復・波動調整動能榜（v2.12.0）。

概念借鏡公開工具最大回撤、修復進度與風險調整報酬使用方式，
原創實作。只用本機快取調整後收盤K：近250根最高收盤為前高，
其後最低收盤為谷底；回撤%=(收盤/前高-1)*100，修復進度=
(收盤-谷底)/(前高-谷底)*100（前高即今日或無回撤者進度100）。
波動調整動能=近60日報酬% / 近60日日報酬標準差年化%（非
Sharpe，不扣無風險利率，明示口徑）。條件逐項列示、不合成
新分數；狀態描述非買賣建議。單日|漲跌|>11%視為歷史未調整/
異常列排除（同支撐壓力榜口徑）。
"""
LOGIC_VERSION = 126  # v2.12.0 回撤修復/波動調整動能榜
MAX_DAILY_MOVE_PCT = 11.0
BOARDS = ("recovery_in_progress", "near_recovery",
          "deep_drawdown", "vol_adj_momentum")


def build_drawdown_recovery_boards(prices, names=None, min_bars=120,
                                   top_n=20):
    import math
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
        win = c[-250:]
        from engines.anomaly_filter import anomaly_reason as _anom
        if _anom(c.tolist(),
                 grp["volume"].tolist() if "volume" in grp.columns else None):
            anomaly += 1
            anomaly_tickers.append(str(ticker))
            continue
        peak_i = int(win.argmax())
        peak = float(win[peak_i])
        trough = float(win[peak_i:].min())
        drawdown = (c[-1] / peak - 1) * 100
        progress = (100.0 if peak <= trough else
                    (c[-1] - trough) / (peak - trough) * 100)
        rebound = (c[-1] / trough - 1) * 100 if trough > 0 else None
        ret60 = (c[-1] / c[-61] - 1) * 100 if len(c) > 60 else None
        rets = c[-60:] / c[-61:-1] - 1 if len(c) > 60 else None
        vol_ann = None
        if rets is not None and len(rets) > 1:
            sd = float(pd.Series(rets).std(ddof=1))
            if sd > 0:
                vol_ann = sd * math.sqrt(252) * 100
        vam = (ret60 / vol_ann) if (ret60 is not None and vol_ann) else None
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
            "近250根前高": round(peak, 2),
            "距前高回撤%": round(float(drawdown), 2),
            "前高後谷底": round(trough, 2),
            "谷底反彈%": round(float(rebound), 2) if rebound is not None else None,
            "修復進度%": round(float(progress), 1),
            "近60日報酬%": round(float(ret60), 2) if ret60 is not None else None,
            "年化波動%（60日）": round(float(vol_ann), 2) if vol_ann else None,
            "波動調整動能": round(float(vam), 3) if vam is not None else None,
            "量比20日": round(vol_ratio, 2) if vol_ratio is not None else None,
            "相對MA60%": round(float((c[-1] / ma60 - 1) * 100), 2),
            "視窗根數": int(len(win)), "日期": as_of,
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
        # 修復中：曾深回撤、已自谷底修復三至七成
        "recovery_in_progress": _board(
            (base["距前高回撤%"] <= -10) & (base["修復進度%"] >= 30)
            & (base["修復進度%"] < 70),
            ["修復進度%", "量比20日"], [False, False]),
        # 接近修復完成：進度≥85%且仍低於前高（已創新高者不入）
        "near_recovery": _board(
            (base["修復進度%"] >= 85) & (base["距前高回撤%"] < 0)
            & (base["距前高回撤%"] >= -15),
            ["修復進度%", "量比20日"], [False, False]),
        "deep_drawdown": _board(
            base["距前高回撤%"] <= -40,
            ["距前高回撤%", "量比20日"], [True, False]),
        "vol_adj_momentum": _board(
            (base["近60日報酬%"] > 0) & base["波動調整動能"].notna(),
            ["波動調整動能", "量比20日"], [False, False]),
    }
    return {"as_of": as_of, "eligible": eligible, "computable": len(base),
            "excluded_invalid_price": invalid,
            "excluded_anomaly_unadjusted": anomaly,
            "anomaly_tickers": anomaly_tickers,
            "excluded_nonrep": excluded, "boards": boards,
            "counts": dict(zip(boards, totals))}


def scan_drawdown_recovery_boards(db_path=None, top_n=20):
    from engines.price_tail_loader import load_price_tail, filter_non_etf
    prices, names, etf = load_price_tail(db_path)
    return build_drawdown_recovery_boards(
        filter_non_etf(prices, etf), names=names, top_n=top_n)
