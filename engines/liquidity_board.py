# -*- coding: utf-8 -*-
"""流動性・衝擊成本榜（v2.12.4）。

概念借鏡公開文獻 Amihud 非流動性指標與成交值/零量天數使用方式，
原創實作。只用本機快取調整後日K：Amihud20=近20日平均
|日報酬|/成交值（億元），越高單位成交值造成的價格衝擊越大；
成交值以收盤價×成交股數估計（調整後口徑，明示非官方成交值）。
單位鑑別：Amihud 以「每億元成交值」計，|日報酬|2%÷成交值0.1億元=0.20，
故低流動性高衝擊門檻 Amihud≥0.20 且均成交值<0.5億元（舊門檻0.05
在成交值<1億母體幾乎全數通過、無鑑別力）。零量日（成交值0）不進
Amihud 分母與平均天數，另以近20日零量天數揭露；前40日均成交值=
近20日之前40個交易日（第-60至-21根），改善榜另設基期下限
前40日均成交值≥0.1億元，避免極小基期倍數灌水。
條件逐項列示、不合成新分數；狀態描述非買賣建議。
異常列排除同共用口徑（engines.anomaly_filter）。
"""
LOGIC_VERSION = 124  # v2.12.4 流動性榜門檻/精度/口徑修正
BOARDS = ("high_liquidity", "low_liquidity_amihud",
          "liquidity_improving", "zero_volume_risk")


def build_liquidity_boards(prices, names=None, min_bars=120, top_n=20):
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
        v = (grp["volume"].fillna(0).to_numpy(dtype=float)
             if "volume" in grp.columns else None)
        from engines.anomaly_filter import anomaly_reason as _anom
        if _anom(c.tolist(), v.tolist() if v is not None else None):
            anomaly += 1
            anomaly_tickers.append(str(ticker))
            continue
        if v is None or len(v) < 61:
            invalid += 1
            continue
        # 成交值估計（億元）=收盤×股數/1e8；volume 口徑同快取（股）
        amt = c * v / 1e8
        amt20 = float(amt[-20:].mean())
        amt_prev = float(amt[-60:-20].mean()) if len(amt) >= 60 else 0.0
        rets = abs(c[1:] / c[:-1] - 1)
        # Amihud20：近20日 |報酬|/成交值(億元) 平均，成交值0日跳過
        ratios = [float(rets[-20 + i] / amt[-20 + i])
                  for i in range(20) if amt[-20 + i] > 0]
        amihud = float(sum(ratios) / len(ratios)) if ratios else None
        zero20 = int((v[-20:] <= 0).sum())
        vol_ratio = (float(v[-1] / v[-21:-1].mean())
                     if v[-21:-1].mean() > 0 else None)
        rows.append({
            "代號": str(ticker), "名稱": names.get(str(ticker), ""),
            "收盤": round(float(c[-1]), 2),
            "漲跌%（對前收）": round(float((c[-1] / c[-2] - 1) * 100), 2),
            "近20日均成交值估計(億元)": round(amt20, 4),
            "前40日均成交值估計(億元)": round(amt_prev, 4),
            "成交值變化倍數": (round(amt20 / amt_prev, 2)
                               if amt_prev > 0 else None),
            "Amihud非流動性20(每億元)": (round(amihud, 6)
                                  if amihud is not None else None),
            "近20日零量天數": zero20,
            "Amihud計算天數(排除零量日)": len(ratios),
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
        # 高流動性：近20日均成交值估計≥5億元
        "high_liquidity": _board(
            base["近20日均成交值估計(億元)"] >= 5,
            ["近20日均成交值估計(億元)"], [False]),
        # 低流動性高衝擊：Amihud≥0.20/億元 且均成交值<0.5億元
        "low_liquidity_amihud": _board(
            (base["Amihud非流動性20(每億元)"] >= 0.20)
            & (base["近20日均成交值估計(億元)"] < 0.5),
            ["Amihud非流動性20(每億元)"], [False]),
        # 流動性改善：倍數≥2、均成交值≥0.5億、基期前40日≥0.1億
        "liquidity_improving": _board(
            (base["成交值變化倍數"] >= 2)
            & (base["前40日均成交值估計(億元)"] >= 0.1)
            & (base["近20日均成交值估計(億元)"] >= 0.5),
            ["成交值變化倍數"], [False]),
        # 零量風險：近20日零量≥3天
        "zero_volume_risk": _board(
            base["近20日零量天數"] >= 3,
            ["近20日零量天數", "近20日均成交值估計(億元)"],
            [False, True]),
    }
    return {"as_of": as_of, "eligible": eligible, "computable": len(base),
            "excluded_invalid_price": invalid,
            "excluded_anomaly_unadjusted": anomaly,
            "anomaly_tickers": anomaly_tickers,
            "excluded_nonrep": excluded, "boards": boards,
            "counts": dict(zip(boards, totals))}


def scan_liquidity_boards(db_path=None, top_n=20):
    from engines.price_tail_loader import load_price_tail, filter_non_etf
    prices, names, etf = load_price_tail(db_path)
    return build_liquidity_boards(
        filter_non_etf(prices, etf), names=names, top_n=top_n)
