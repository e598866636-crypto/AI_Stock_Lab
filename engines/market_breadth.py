# -*- coding: utf-8 -*-
"""市場寬度＋類股輪動 RS（v2.9.97 新增，原創實作）。

概念參考公開分析站的市場寬度（騰落線、新高新低、站上均線比例）
與類股相對強弱象限，全部以 TQAI 本機日線快取自算，不抓外部資料：
- 寬度：漲跌家數、站上 MA20/60/200 比例、250 日新高−新低、
  騰落線（AD line）累加；分位以快取可回溯樣本計算並標示起訖，
  不宣稱長期歷史分位。
- 類股 RS：官方產業別等權／中位數報酬，RS＝類股報酬−基準報酬，
  RS 動能＝RS 近 5 交易日變化，四象限領漲/轉弱/落後/轉強。
universe 為快取內普通股（四碼數字、非 ETF 名錄判定由呼叫端傳入），
代表日落後檔排除並計數明示；寬度失真風險以 universe 檔數標示。
狀態描述，非買賣訊號。
"""
from __future__ import annotations

import statistics
from collections import defaultdict

LOGIC_VERSION = 97

CALIBER = ("市場寬度/類股RS為本程式以本機日線快取自算：universe=快取普通股、"
           "代表日落後檔排除；分位為快取樣本內分位（標起訖），非長期歷史分位；"
           "狀態描述非買賣訊號")


def _series_by_ticker(rows):
    """rows: [(ticker, date, close)] -> {ticker: [(date, close)...] 升冪}。"""
    out = defaultdict(list)
    for ticker, d, close in rows:
        try:
            c = float(close)
        except (TypeError, ValueError):
            continue
        if c > 0:
            out[str(ticker)].append((str(d), c))
    for t in out:
        out[t].sort()
    return dict(out)


def _pct(values, q):
    if not values:
        return None
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))
    return s[idx]


def compute_breadth(rows, *, representative_date=None, min_history=20):
    """rows: [(ticker,date,close)] 普通股日線。回傳寬度 dict。

    代表日 = representative_date 或全體最新日期；最後一根不在代表日
    者排除（落後檔計數）。MA 比例分母為歷史足夠檔數，逐項明示。
    """
    series = _series_by_ticker(rows)
    if not series:
        return {"status": "empty", "caliber": CALIBER}
    rep = representative_date or max(s[-1][0] for s in series.values())
    included, lagging = {}, 0
    for t, s in series.items():
        if s[-1][0] == rep and len(s) >= 2:
            included[t] = s
        else:
            lagging += 1
    if not included:
        return {"status": "empty", "representative_date": rep,
                "lagging_excluded": lagging, "caliber": CALIBER}
    up = down = flat = 0
    above = {20: [0, 0], 60: [0, 0], 200: [0, 0]}  # [站上, 分母]
    new_high = new_low = 0
    for s in included.values():
        closes = [c for _, c in s]
        if closes[-1] > closes[-2]:
            up += 1
        elif closes[-1] < closes[-2]:
            down += 1
        else:
            flat += 1
        for w in above:
            if len(closes) >= w:
                above[w][1] += 1
                if closes[-1] > sum(closes[-w:]) / w:
                    above[w][0] += 1
        window = closes[-250:]
        if len(window) >= min_history:
            if closes[-1] >= max(window):
                new_high += 1
            if closes[-1] <= min(window):
                new_low += 1
    # 騰落線與站上MA60比例歷史（樣本內分位用）：逐日重算近 250 日
    dates = sorted({d for s in included.values() for d, _ in s})[-250:]
    # 前綴和 + 指標走訪，避免逐日全掃歷史（雲端 800+ 檔效能）
    prepared = {}
    for t, s in included.items():
        ds = [d for d, _ in s]
        cs = [c for _, c in s]
        prefix = [0.0]
        for c in cs:
            prefix.append(prefix[-1] + c)
        prepared[t] = (ds, cs, prefix)
    import bisect
    ad_line, ad_hist, ma60_hist = 0, [], []
    prev = {}
    for d in dates:
        du = dd = 0
        a60 = n60 = 0
        for t, (ds, cs, prefix) in prepared.items():
            i = bisect.bisect_right(ds, d) - 1
            if i < 0 or ds[i] != d:
                continue
            c = cs[i]
            if t in prev:
                if c > prev[t]:
                    du += 1
                elif c < prev[t]:
                    dd += 1
            prev[t] = c
            if i >= 59:
                n60 += 1
                if c > (prefix[i + 1] - prefix[i - 59]) / 60:
                    a60 += 1
        ad_line += du - dd
        ad_hist.append((d, ad_line))
        if n60:
            ma60_hist.append((d, a60 / n60 * 100))
    ma60_now = (above[60][0] / above[60][1] * 100) if above[60][1] else None
    ma60_vals = [v for _, v in ma60_hist]
    percentile = None
    if ma60_now is not None and len(ma60_vals) >= 20:
        percentile = sum(1 for v in ma60_vals if v <= ma60_now) / len(ma60_vals) * 100
    return {
        "status": "ok", "representative_date": rep,
        "universe": len(included), "lagging_excluded": lagging,
        "up": up, "down": down, "flat": flat,
        "above_ma_pct": {w: (a / n * 100 if n else None)
                         for w, (a, n) in above.items()},
        "above_ma_denominator": {w: n for w, (a, n) in above.items()},
        "new_high_250": new_high, "new_low_250": new_low,
        "net_new_high": new_high - new_low,
        "ad_line": ad_line, "ad_history": ad_hist,
        "ma60_pct_sample_percentile": percentile,
        "sample_start": dates[0] if dates else None,
        "sample_end": dates[-1] if dates else None,
        "sample_days": len(dates), "caliber": CALIBER,
    }


def _ret(closes, days):
    if len(closes) <= days or closes[-1 - days] <= 0:
        return None
    return (closes[-1] / closes[-1 - days] - 1) * 100


def compute_sector_rs(rows, industry_map, *, benchmark_rows=None,
                      representative_date=None):
    """類股 RS 象限。benchmark_rows=[(date,close)]，缺則以 universe
    中位數報酬為基準並明示。回傳 list[dict] 依 RS20 降冪。"""
    series = _series_by_ticker(rows)
    if not series:
        return []
    rep = representative_date or max(s[-1][0] for s in series.values())
    bench = {}
    if benchmark_rows:
        b = sorted((str(d), float(c)) for d, c in benchmark_rows if float(c) > 0)
        closes = [c for _, c in b]
        bench = {20: _ret(closes, 20), 60: _ret(closes, 60)}
        # 5 日前 RS 動能基準：報酬窗平移
        bench["ret20_5ago"] = ((closes[-6] / closes[-26] - 1) * 100
                               if len(closes) > 25 else None)
    groups = defaultdict(list)
    for t, s in series.items():
        ind = (industry_map or {}).get(t)
        if ind and s[-1][0] == rep:
            groups[ind].append([c for _, c in s])
    all20 = [r for ss in groups.values() for r in
             (_ret(c, 20) for c in ss) if r is not None]
    bench20 = bench.get(20)
    bench_label = "加權指數" if bench20 is not None else "universe中位數"
    if bench20 is None and all20:
        bench20 = statistics.median(all20)
    out = []
    for ind, members in groups.items():
        r20 = [r for r in (_ret(c, 20) for c in members) if r is not None]
        r60 = [r for r in (_ret(c, 60) for c in members) if r is not None]
        if len(r20) < 3 or bench20 is None:
            continue
        eq20 = sum(r20) / len(r20)
        rs20 = eq20 - bench20
        r20_5ago = [((c[-6] / c[-26] - 1) * 100) for c in members
                    if len(c) > 25]
        momentum = None
        if r20_5ago and bench.get("ret20_5ago") is not None:
            momentum = rs20 - (sum(r20_5ago) / len(r20_5ago)
                               - bench["ret20_5ago"])
        if momentum is None:
            quadrant = "資料不足"
        elif rs20 >= 0 and momentum >= 0:
            quadrant = "領漲"
        elif rs20 >= 0:
            quadrant = "轉弱"
        elif momentum >= 0:
            quadrant = "轉強"
        else:
            quadrant = "落後"
        out.append({
            "industry": ind, "members": len(members),
            "ret20_equal_weight": eq20,
            "ret20_median": statistics.median(r20),
            "ret60_equal_weight": (sum(r60) / len(r60)) if r60 else None,
            "rs20": rs20, "rs_momentum_5d": momentum,
            "quadrant": quadrant, "benchmark": bench_label,
            "representative_date": rep,
        })
    out.sort(key=lambda x: x["rs20"], reverse=True)
    return out


def load_breadth_from_db(db_path=None):
    """自本機快取讀普通股日線（四碼數字、名錄非 ETF）算寬度+RS。"""
    import os
    import sqlite3

    from engines.config import resolve_db_path
    path = resolve_db_path(db_path)
    if not os.path.exists(path):
        return {"status": "empty", "caliber": CALIBER}, []
    conn = sqlite3.connect(path)
    try:
        etf = {r[0] for r in conn.execute(
            "SELECT code FROM stock_directory WHERE is_etf=1")}
        industry = {r[0]: r[1] for r in conn.execute(
            "SELECT code, industry FROM stock_directory "
            "WHERE industry IS NOT NULL AND industry<>''")}
        rows = conn.execute(
            "SELECT ticker, date, close FROM stock_prices "
            "WHERE close>0 AND COALESCE(is_intraday_estimate,0)=0").fetchall()
        bench = conn.execute(
            "SELECT date, close FROM stock_prices WHERE ticker='^TWII' "
            "AND close>0 ORDER BY date").fetchall()
    finally:
        conn.close()
    ordinary = [(t, d, c) for t, d, c in rows
                if len(str(t)) == 4 and str(t).isdigit() and t not in etf]
    breadth = compute_breadth(ordinary)
    rs = compute_sector_rs(ordinary, industry, benchmark_rows=bench,
                           representative_date=breadth.get("representative_date"))
    return breadth, rs
