# -*- coding: utf-8 -*-
"""Anna 股票操作區：Anna 從台股挑選四種週期候選（狀態描述、無獲利保證）。

週期與判準（依 TQAI 因子研究證據）：
- 波段（2-8 週）：trend_score>=70、站上季線、mom60>0，乖離月線不過大。
  中期趨勢因子是 TQAI 唯一有弱正向證據的訊號（20 日 IC 約 0.05-0.09）。
- 長線（6 個月+）：trend_score 高、mom60 強、價格站上季線且回檔不破，
  以趨勢延續為前提，分批布局、季線為失效線。
- 短線（1-5 日）：盤中強勢（MIS 漲幅、量能），高風險、證據弱，
  只列觀察並明示追價風險。
- 隔日沖：盤中漲幅與量能極端者，風險最高，TQAI 無證據支持其期望值，
  明示可能隔日跳空虧損，僅供紀律交易者參考。
機率為判斷式估計、未經校準；最終交易由使用者執行，不自動下單。
"""
from __future__ import annotations

HORIZONS = ["短線", "隔日沖", "波段", "長線"]

RISK_RULES = [
    "單檔部位上限：總資金 25%；隔日沖單檔上限 5%",
    "弱勢股（trend_score < 45 或跌破季線）不列入任何週期推薦",
    "波段/長線失效線：收盤跌破季線或 score 跌破 45，計畫作廢",
    "短線/隔日沖：開盤跳空逾 3% 不追，停損當日執行不凹單",
    "機率為判斷式估計、未校準；過去趨勢不保證未來獲利",
]


def _quote_time(q):
    d, t = str(q.get("date") or ""), q.get("time")
    if len(d) == 8 and d.isdigit():
        d = f"{d[:4]}-{d[4:6]}-{d[6:]}"
    return " ".join(x for x in (d, t) if x) or None


# 進場/停損/目標以「顯示價格」為錨的比例（盤中價優先，快取收盤次之）
_ANCHOR = {  # horizon: (entry_low, entry_high, stop, target)
    "短線": (0.98, 1.00, 0.97, 1.05),
    "隔日沖": (0.99, 1.00, 0.97, 1.04),
    "波段": (0.95, 1.00, 0.92, 1.15),
    "長線": (0.92, 1.00, 0.88, 1.25),
}
_ANCHOR_NOTE = {
    "短線": "回測盤中均價不追高", "隔日沖": "尾盤強勢不破高點才考慮",
    "波段": "回測月線附近分批", "長線": "回檔季線附近分批布局",
}
_STOP_NOTE = {
    "短線": "或跌破開盤價", "隔日沖": "隔日開盤跌破即出場",
    "波段": "或收盤跌破季線", "長線": "或季線下彎且 score<45",
}


def _anchor_levels(pick):
    price, hz = pick.get("price"), pick["horizon"]
    if not price:
        pick["entry_zone"] = pick["stop"] = pick["target"] = "無價格資料，不估算"
        return pick
    lo, hi, stop, tgt = _ANCHOR[hz]
    basis = "盤中價" if pick["price_source"].startswith("MIS") else "快取收盤（非即時）"
    pick["entry_zone"] = f"{price*lo:,.2f}–{price*hi:,.2f}（以{basis}為錨；{_ANCHOR_NOTE[hz]}）"
    pick["stop"] = f"{price*stop:,.2f}（{basis} {(stop-1)*100:.0f}%）{_STOP_NOTE[hz]}"
    pick["target"] = f"{price*tgt:,.2f}（{basis} +{(tgt-1)*100:.0f}% 分批落袋）"
    return pick


def attach_intraday_prices(picks: dict, intraday: dict | None) -> dict:
    """把 MIS 盤中價併入各週期 pick；抓不到者標明快取收盤與日期，絕不冒充即時價。"""
    intraday = intraday or {}
    for lst in picks.values():
        for pk in lst:
            q = intraday.get(pk["code"]) or {}
            if q.get("price") is not None and q.get("traded", True):
                pk["price"] = q["price"]
                pk["change_pct"] = q.get("change_pct")
                pk["quote_time"] = _quote_time(q)
                pk["price_source"] = f"MIS 盤中價 {pk['quote_time'] or ''}".strip()
            else:
                pk["price"] = pk.get("cached_close")
                pk["change_pct"] = None
                pk["quote_time"] = None
                pk["price_source"] = f"快取收盤 {pk.get('cached_date') or '日期未知'}（非即時）"
            _anchor_levels(pk)
    return picks


def _pick(row, horizon, rationale, invalidation, prob):
    return {"horizon": horizon, "code": row.get("代號") or row.get("code"),
            "name": row.get("名稱") or row.get("name", ""),
            "price": None, "change_pct": None, "quote_time": None,
            "price_source": "未定價",
            "cached_close": row.get("收盤") or row.get("close") or row.get("price"),
            "cached_date": row.get("日期") or row.get("date"),
            "trend_score": row.get("trend_score"),
            "rationale": rationale, "entry_zone": "", "stop": "", "target": "",
            "invalidation": invalidation, "probability": prob}


def select_picks(scan_rows: list[dict], intraday: dict | None = None,
                 top_n: int = 5) -> dict:
    """scan_rows: scan_cached_strength 結果 dict 清單（代號/名稱/close/
    trend_score/mom60%/狀態）。intraday: {code: MIS quote}。
    回傳 {horizon: [pick,...]}。"""
    intraday = intraday or {}
    rows = [r for r in scan_rows if r.get("trend_score") is not None]
    strong = [r for r in rows if r["trend_score"] >= 70
              and ((r.get("60日漲幅%") if r.get("60日漲幅%") is not None else r.get("mom60%")) or 0) > 0]
    strong.sort(key=lambda r: r["trend_score"], reverse=True)

    swing = [_pick(r, "波段",
                   f"trend_score {r['trend_score']:.0f} 強勢、mom60 {(r.get('60日漲幅%') or r.get('mom60%') or 0):+.1f}%，中期趨勢延續",
                   "score 跌破 45 或跌破季線", "約 55-60%（判斷式、未校準）")
             for r in strong[:top_n]]
    long_term = [_pick(r, "長線",
                       f"trend_score {r['trend_score']:.0f}、mom60 {(r.get('60日漲幅%') or r.get('mom60%') or 0):+.1f}%，長趨勢向上",
                       "跌破季線且月線下彎", "約 55%（判斷式、未校準）")
                 for r in sorted(strong, key=lambda r: ((r.get("60日漲幅%") if r.get("60日漲幅%") is not None else r.get("mom60%")) or 0),
                                 reverse=True)[:top_n]]

    def intraday_rank(min_pct):
        cand = []
        for r in rows:
            q = intraday.get(r.get("代號") or r.get("code"))
            if q and q.get("change_pct") is not None and q["change_pct"] >= min_pct \
                    and r["trend_score"] >= 45:
                cand.append((q["change_pct"], r, q))
        cand.sort(reverse=True, key=lambda x: x[0])
        return cand[:top_n]

    short = [_pick(r, "短線",
                   f"盤中 {q['change_pct']:+.1f}%、trend_score {r['trend_score']:.0f}，短線動能強（證據弱、高風險）",
                   "量縮跌破月線", "約 50%（判斷式、未校準）")
             for _pct, r, q in intraday_rank(2.0)]
    overnight = [_pick(r, "隔日沖",
                       f"盤中 {q['change_pct']:+.1f}% 強勢收高（風險最高、可能隔日跳空虧損）",
                       "尾盤翻黑或量能急縮", "約 45-50%（判斷式、未校準）")
                 for _pct, r, q in intraday_rank(4.0)]
    return attach_intraday_prices(
        {"短線": short, "隔日沖": overnight, "波段": swing, "長線": long_term}, intraday)
