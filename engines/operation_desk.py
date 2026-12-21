# -*- coding: utf-8 -*-
"""Anna 股票操作區：持股操作判斷（狀態描述，非買賣建議、無獲利保證）。

判斷規則（依 TQAI 因子研究：中期趨勢因子弱正向、弱勢攤平無證據支持）：
- 強勢（score>=70 且站上季線）+ 獲利：續抱，月線為移動停利；乖離月線
  >15% 建議分批落袋一部分。
- 強勢但成本套牢（進場點差）：反彈減碼，不攤平。
- 弱勢（score<45 或跌破季線）：不加碼攤平；虧損擴大或跌破前低出場觀察，
  等 score 回 45 以上且站回季線才重新評估。
- 風控：單檔部位上限、停損參考（成本 -15% 或跌破季線）、停利分批。
最終交易決策由使用者本人執行，TQAI 不自動下單。
"""
from __future__ import annotations

DEFAULT_HOLDINGS = [
    {"code": "2464", "name": "盟立", "market": "tse", "cost": 144.0, "shares": 0},
    {"code": "1591", "name": "駿吉-KY", "market": "otc", "cost": 58.5, "shares": 0},
    {"code": "3441", "name": "聯一光", "market": "otc", "cost": 168.0, "shares": 0},
    {"code": "2409", "name": "友達", "market": "tse", "cost": 23.0, "shares": 0},
    {"code": "1312", "name": "國喬", "market": "tse", "cost": 13.0, "shares": 0},
]

RISK_RULES = [
    "單檔部位上限：總資金 25%（超過先減碼再談加碼）",
    "弱勢股（trend_score < 45 或跌破季線）禁止攤平加碼",
    "停損參考：成本虧損達 15% 且趨勢弱勢，出場或大幅減碼，不凹單",
    "停利：強勢獲利股乖離月線 >15% 分批落袋，餘股以月線移動停利",
    "加碼條件：score >= 70、站上季線、回測月線不破，三者同時成立",
    "每日只依收盤確認調整計畫，盤中急漲急跌不追價殺低",
]


def judge(price, cost, score, sma20=None, sma60=None) -> dict:
    """回傳操作判斷 dict：action/reason/thresholds。資料不足回觀察。"""
    if not price or not cost:
        return {"action": "觀察", "reason": "價格或成本資料不足", "pnl_pct": None}
    pnl = round((price / cost - 1) * 100, 1)
    strong = score is not None and score >= 70 and (sma60 is None or price > sma60)
    weak = score is not None and (score < 45 or (sma60 is not None and price < sma60))
    dev20 = round((price / sma20 - 1) * 100, 1) if sma20 else None
    if strong and pnl > 0:
        if dev20 is not None and dev20 > 15:
            return {"action": "分批落袋＋續抱", "pnl_pct": pnl,
                    "reason": f"強勢獲利但乖離月線 {dev20}%，先落袋一部分，餘股月線移動停利"}
        return {"action": "續抱", "pnl_pct": pnl,
                "reason": "強勢且獲利，月線未破不賣"}
    if strong and pnl <= 0:
        return {"action": "反彈減碼", "pnl_pct": pnl,
                "reason": "趨勢強但成本在高檔（進場點差），反彈先降部位，不攤平"}
    if weak:
        if pnl <= -15:
            return {"action": "出場觀察／大幅減碼", "pnl_pct": pnl,
                    "reason": "弱勢且虧損達停損參考，不凹單、不攤平；等 score 回 45 且站回季線再評估"}
        return {"action": "持有觀察，不加碼", "pnl_pct": pnl,
                "reason": "弱勢未止，站回季線且 score 回 45 前不加碼"}
    return {"action": "觀察", "pnl_pct": pnl,
            "reason": "中性狀態，等 score 突破 70 或跌破 45 再調整"}
