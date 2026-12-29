# -*- coding: utf-8 -*-
"""量價分佈 Volume Profile＋錨定 VWAP（v2.10.3）。

概念借鏡公開看盤工具的 Volume Profile（POC/價值區）與 Anchored
VWAP 使用方式，原創實作。只用本機日K：每根K棒成交量依其高低區間
均勻分配到價格格（日K近似，非逐筆成交分佈，明示口徑）。
狀態描述，非買賣建議。
"""
LOGIC_VERSION = 103


def volume_profile(df, bins=24, value_area_pct=0.70):
    """df: date/open/high/low/close/volume。回 POC/VAH/VAL/分佈表。"""
    import pandas as pd
    empty = {"status": "insufficient", "poc": None, "vah": None,
             "val": None, "profile": pd.DataFrame(),
             "message": "K線或成交量不足，量價分佈不可算。"}
    if df is None or len(df) < 20:
        return empty
    d = df.copy()
    for c in ("high", "low", "close", "volume"):
        d[c] = pd.to_numeric(d[c], errors="coerce")
    d = d.dropna(subset=["high", "low", "close", "volume"])
    d = d[(d["volume"] > 0) & (d["high"] >= d["low"])]
    if len(d) < 20:
        return empty
    lo, hi = float(d["low"].min()), float(d["high"].max())
    if hi <= lo:
        return empty
    width = (hi - lo) / bins
    vols = [0.0] * bins
    for _, r in d.iterrows():
        span = float(r["high"] - r["low"])
        if span <= 0:
            idx = min(bins - 1, int((float(r["close"]) - lo) / width))
            vols[idx] += float(r["volume"])
            continue
        for i in range(bins):
            b_lo, b_hi = lo + i * width, lo + (i + 1) * width
            overlap = max(0.0, min(float(r["high"]), b_hi)
                          - max(float(r["low"]), b_lo))
            if overlap > 0:
                vols[i] += float(r["volume"]) * overlap / span
    total = sum(vols)
    if total <= 0:
        return empty
    poc_i = max(range(bins), key=lambda i: vols[i])
    # 價值區：由 POC 向外擴張（取量較大側）至涵蓋 value_area_pct
    lo_i = hi_i = poc_i
    covered = vols[poc_i]
    while covered < total * value_area_pct and (lo_i > 0 or hi_i < bins - 1):
        down = vols[lo_i - 1] if lo_i > 0 else -1
        up = vols[hi_i + 1] if hi_i < bins - 1 else -1
        if up >= down:
            hi_i += 1
            covered += vols[hi_i]
        else:
            lo_i -= 1
            covered += vols[lo_i]
    profile = pd.DataFrame({
        "價格下緣": [round(lo + i * width, 2) for i in range(bins)],
        "價格上緣": [round(lo + (i + 1) * width, 2) for i in range(bins)],
        "成交量占比%": [round(v / total * 100, 2) for v in vols],
    })
    return {"status": "ok", "bars": int(len(d)),
            "poc": round(lo + (poc_i + 0.5) * width, 2),
            "vah": round(lo + (hi_i + 1) * width, 2),
            "val": round(lo + lo_i * width, 2),
            "value_area_pct": round(covered / total * 100, 1),
            "profile": profile,
            "message": "日K近似分佈（量依高低區間均勻分配），非逐筆成交。"}


def anchored_vwap(df, anchor="swing_low", lookback=120):
    """錨定 VWAP：anchor=swing_low/swing_high（區間極值日）或日期字串。

    回 vwap/anchor_date/現價偏離%；資料不足明示。
    """
    import pandas as pd
    empty = {"status": "insufficient", "vwap": None,
             "anchor_date": None, "deviation_pct": None,
             "message": "K線不足，錨定 VWAP 不可算。"}
    if df is None or len(df) < 10:
        return empty
    d = df.copy()
    d["date"] = d["date"].astype(str).str[:10]
    for c in ("high", "low", "close", "volume"):
        d[c] = pd.to_numeric(d[c], errors="coerce")
    d = d.dropna(subset=["high", "low", "close", "volume"]).sort_values("date")
    d = d[d["volume"] > 0]
    if len(d) < 10:
        return empty
    if anchor == "swing_low":
        window = d.tail(lookback)
        anchor_date = str(window.loc[window["low"].idxmin(), "date"])
    elif anchor == "swing_high":
        window = d.tail(lookback)
        anchor_date = str(window.loc[window["high"].idxmax(), "date"])
    else:
        anchor_date = str(anchor)[:10]
    seg = d[d["date"] >= anchor_date]
    if len(seg) < 2 or seg["volume"].sum() <= 0:
        return empty
    typical = (seg["high"] + seg["low"] + seg["close"]) / 3
    vwap = float((typical * seg["volume"]).sum() / seg["volume"].sum())
    last = float(seg["close"].iloc[-1])
    return {"status": "ok", "vwap": round(vwap, 2),
            "anchor_date": anchor_date, "bars": int(len(seg)),
            "deviation_pct": round((last / vwap - 1) * 100, 2) if vwap else None,
            "message": "錨定日以來量加權平均價（典型價口徑）。"}
