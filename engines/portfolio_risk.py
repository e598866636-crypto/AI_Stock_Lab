"""engines/portfolio_risk.py — 投資組合風控（v2.9.88）。

純函數：產業/單檔集中度（HHI）、持股報酬相關性、單日風險上限檢查。
輸入不足明示，不編造；VaR 為常態近似，僅供風險量級參考。
"""

LOGIC_VERSION = 89


def concentration(weights: dict, industries: dict | None = None) -> dict:
    """weights: {code: weight}（任意正數，內部正規化）。"""
    clean = {str(k): float(v) for k, v in (weights or {}).items()
             if v is not None and float(v) > 0}
    total = sum(clean.values())
    if not clean or total <= 0:
        return {"status": "insufficient_data", "message": "無有效持股權重"}
    w = {k: v / total for k, v in clean.items()}
    hhi = sum(v * v for v in w.values())
    top_code = max(w, key=w.get)
    industry_w: dict = {}
    for code, weight in w.items():
        ind = (industries or {}).get(code) or "未分類"
        industry_w[ind] = industry_w.get(ind, 0.0) + weight
    top_industry = max(industry_w, key=industry_w.get)
    flags = []
    if w[top_code] >= 0.30:
        flags.append(f"🔴 單檔集中：{top_code} 占 {w[top_code]:.1%}（≥30%）")
    if industry_w[top_industry] >= 0.50 and top_industry != "未分類":
        flags.append(f"🟡 產業集中：{top_industry} 占 {industry_w[top_industry]:.1%}（≥50%）")
    if hhi >= 0.25:
        flags.append(f"🟡 HHI {hhi:.3f} 偏高，組合接近少數檔主導")
    return {"status": "ok", "weights": w, "hhi": round(hhi, 4),
            "effective_n": round(1 / hhi, 2), "top_code": top_code,
            "top_weight": round(w[top_code], 4),
            "industry_weights": {k: round(v, 4) for k, v in
                                 sorted(industry_w.items(), key=lambda x: -x[1])},
            "top_industry": top_industry, "flags": flags}


def correlation_summary(returns) -> dict:
    """returns: DataFrame（欄=代碼，列=日報酬）。回傳平均/最高兩兩相關。"""
    import pandas as pd
    if returns is None or not hasattr(returns, "corr"):
        return {"status": "insufficient_data", "message": "無報酬序列"}
    df = returns.dropna(how="all")
    cols = [c for c in df.columns if df[c].notna().sum() >= 20]
    if len(cols) < 2:
        return {"status": "insufficient_data",
                "message": f"可用序列不足（{len(cols)} 檔，需 ≥2 檔各 ≥20 日）"}
    corr = df[cols].corr(min_periods=20)
    pairs = []
    for i, a in enumerate(cols):
        for b in cols[i + 1:]:
            v = corr.loc[a, b]
            if pd.notna(v):
                pairs.append((str(a), str(b), float(v)))
    if not pairs:
        return {"status": "insufficient_data", "message": "重疊交易日不足，無法計算相關性"}
    avg = sum(p[2] for p in pairs) / len(pairs)
    top = max(pairs, key=lambda p: p[2])
    flags = []
    if avg >= 0.6:
        flags.append(f"🟡 平均相關 {avg:.2f} 偏高，分散效果有限")
    if top[2] >= 0.85:
        flags.append(f"🔴 {top[0]} 與 {top[1]} 相關 {top[2]:.2f}，近似同一曝險")
    return {"status": "ok", "avg_corr": round(avg, 3),
            "max_pair": {"a": top[0], "b": top[1], "corr": round(top[2], 3)},
            "pairs": len(pairs), "flags": flags}


def daily_risk_limit(weights: dict, daily_vol_pct: dict,
                     limit_pct: float = 2.0) -> dict:
    """單日風險上限：以加權波動上界（全相關假設）對照上限，保守估計。"""
    conc = concentration(weights)
    if conc["status"] != "ok":
        return conc
    covered = {c: w for c, w in conc["weights"].items()
               if daily_vol_pct.get(c) is not None}
    if not covered:
        return {"status": "insufficient_data", "message": "無波動率資料"}
    coverage = sum(covered.values())
    upper_vol = sum(w * float(daily_vol_pct[c]) for c, w in covered.items())
    var95 = 1.645 * upper_vol
    return {"status": "ok", "coverage": round(coverage, 4),
            "weighted_daily_vol_pct_upper": round(upper_vol, 3),
            "var95_pct_normal_approx": round(var95, 3),
            "limit_pct": limit_pct, "breach": bool(var95 > limit_pct),
            "note": "全相關上界＋常態近似，非精確 VaR；覆蓋率未滿 100% 時僅代表已覆蓋部分"}


def weights_from_watchlist(rows, prices=None) -> dict:
    """自選清單→權重：市值=股數×(最新價或進場價)；缺股數/價格者列 excluded，不等權冒充。"""
    weights, excluded = {}, []
    for r in rows or []:
        code = str(r.get("ticker") or r.get("code") or "").strip()
        try:
            shares = float(r.get("shares") or 0)
        except (TypeError, ValueError):
            shares = 0
        price = (prices or {}).get(code) or r.get("entry_price")
        try:
            price = float(price) if price else 0
        except (TypeError, ValueError):
            price = 0
        if code and shares > 0 and price > 0:
            weights[code] = shares * price
        elif code:
            excluded.append(code)
    if not weights:
        return {"status": "insufficient_data", "weights": {}, "excluded": excluded,
                "message": "自選清單無同時具股數與價格的部位（請於個股分析填部位資訊），不以等權冒充"}
    return {"status": "ok", "weights": weights, "excluded": excluded,
            "message": f"以 {len(weights)} 檔部位市值計算" + (f"；排除缺部位 {len(excluded)} 檔" if excluded else "")}
