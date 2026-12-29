"""engines/stock_health_card.py — 個股六項體檢卡（v2.9.95）。

純函數、原創實作。六項各給燈號（佳/中/弱/資料不足）＋依據數字，
規則如下（狀態描述，非買賣訊號；不合成總分，避免重複計分）：

1. 趨勢：趨勢強度指數 >=70 佳、45–70 中、<45 弱；
   無指數時以收盤 vs 季線（sma_60）：站上佳、跌破弱。
2. 估值：PE 歷史分位 <=30 佳、30–70 中、>70 弱（低分位＝相對自身
   歷史便宜，不保證低估）；無分位時 PE 水準 <=15 佳、15–25 中、>25 弱；
   PE 非正值（EPS 為負）或缺值＝資料不足。
3. 股利：殖利率 >=5% 佳、3%–5% 中、<3% 弱（與股利品質卡同規則）。
4. 籌碼：法人近5日合計 >0 佳、=0 中、<0 弱；無5日合計時看連續
   買超/賣超天數：連買 >=3 佳、連賣 >=3 弱、其餘中；皆無＝資料不足。
5. 營收：月營收年增 >=10% 佳、0%–10% 中、<0% 弱。
6. 風險：季線乖離 |bias| <=10% 佳、<=20% 中、>20% 弱；年化波動
   <=30% 佳、<=50% 中、>50% 弱；負債比 <=50% 佳、<=70% 中、>70% 弱。
   有多項時取最弱者為燈號（風險取最差面向）；皆無＝資料不足。
"""
import math

LOGIC_VERSION = 95

_ICONS = {"佳": "🟢", "中": "🟡", "弱": "🔴", "資料不足": "⚪"}
_ORDER = {"弱": 0, "中": 1, "佳": 2}


def _num(value):
    try:
        if value in (None, "", "-", "--"):
            return None
        out = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(out) or math.isinf(out) else out


def _item(key, label, light, basis):
    return {"key": key, "label": label, "light": light,
            "icon": _ICONS[light], "basis": basis}


def build_health_card(*, trend_score=None, close=None, sma60=None,
                      pe=None, pe_percentile=None,
                      dividend_yield_pct=None,
                      institutional_net_5d_lots=None,
                      streak_days=None, streak_direction=None,
                      revenue_yoy_pct=None, revenue_label="月營收年增",
                      bias60_pct=None, volatility_pct=None,
                      debt_ratio_pct=None) -> dict:
    """組六項體檢卡；所有輸入可缺，缺項燈號＝資料不足並明示。"""
    trend_score, close, sma60 = _num(trend_score), _num(close), _num(sma60)
    pe, pe_percentile = _num(pe), _num(pe_percentile)
    dividend_yield_pct = _num(dividend_yield_pct)
    net5 = _num(institutional_net_5d_lots)
    streak_days = _num(streak_days)
    revenue_yoy_pct = _num(revenue_yoy_pct)
    bias60_pct, volatility_pct = _num(bias60_pct), _num(volatility_pct)
    debt_ratio_pct = _num(debt_ratio_pct)
    if bias60_pct is None and close and sma60:
        bias60_pct = round((close / sma60 - 1) * 100, 4)  # 避免浮點誤差跨門檻

    items = []

    # 1 趨勢
    if trend_score is not None:
        light = "佳" if trend_score >= 70 else "中" if trend_score >= 45 else "弱"
        basis = f"趨勢強度指數 {trend_score:.1f}/100"
        if close and sma60:
            basis += f"；收盤 {close:.2f} {'站上' if close > sma60 else '跌破'}季線 {sma60:.2f}"
    elif close and sma60:
        light = "佳" if close > sma60 else "弱"
        basis = (f"趨勢強度指數缺項；收盤 {close:.2f} "
                 f"{'站上' if close > sma60 else '跌破'}季線 {sma60:.2f}")
    else:
        light, basis = "資料不足", "趨勢強度指數與季線皆缺項"
    items.append(_item("trend", "趨勢", light, basis))

    # 2 估值
    if pe_percentile is not None:
        light = ("佳" if pe_percentile <= 30
                 else "中" if pe_percentile <= 70 else "弱")
        basis = f"PE 歷史分位 {pe_percentile:.0f}%（累積歷史）"
        if pe is not None:
            basis += f"；PE {pe:.1f}"
    elif pe is not None and pe > 0:
        light = "佳" if pe <= 15 else "中" if pe <= 25 else "弱"
        basis = f"PE {pe:.1f}（分位累積不足，以水準判讀）"
    elif pe is not None:
        light, basis = "資料不足", f"PE {pe:.1f} 非正值（EPS 為負），估值判讀不成立"
    else:
        light, basis = "資料不足", "PE 缺項（官方估值快照無值）"
    items.append(_item("valuation", "估值", light, basis))

    # 3 股利
    if dividend_yield_pct is not None:
        light = ("佳" if dividend_yield_pct >= 5
                 else "中" if dividend_yield_pct >= 3 else "弱")
        basis = f"殖利率 {dividend_yield_pct:.2f}%"
    else:
        light, basis = "資料不足", "殖利率缺項（官方快照無值）"
    items.append(_item("dividend", "股利", light, basis))

    # 4 籌碼
    if net5 is not None:
        light = "佳" if net5 > 0 else "中" if net5 == 0 else "弱"
        basis = f"三大法人近5日合計 {net5:+,.0f} 張（本機累積）"
        if streak_days and streak_direction in ("buy", "sell", "買超", "賣超"):
            label = "連買" if streak_direction in ("buy", "買超") else "連賣"
            basis += f"；{label} {int(streak_days)} 日"
    elif streak_days is not None and streak_direction in (
            "buy", "sell", "買超", "賣超", "flat", "零方向"):
        if streak_direction in ("buy", "買超") and streak_days >= 3:
            light = "佳"
        elif streak_direction in ("sell", "賣超") and streak_days >= 3:
            light = "弱"
        else:
            light = "中"
        label = {"buy": "連買", "買超": "連買", "sell": "連賣",
                 "賣超": "連賣"}.get(streak_direction, "無連續方向")
        basis = f"法人{label} {int(streak_days)} 日（近5日合計缺項）"
    else:
        light, basis = "資料不足", "法人近5日/法人連續買賣超缺項（本機尚無累積）"
    items.append(_item("chip", "籌碼", light, basis))

    # 5 營收
    if revenue_yoy_pct is not None:
        light = ("佳" if revenue_yoy_pct >= 10
                 else "中" if revenue_yoy_pct >= 0 else "弱")
        basis = f"{revenue_label} {revenue_yoy_pct:+.1f}%"
    else:
        light, basis = "資料不足", f"{revenue_label}缺項（官方月營收快照無值）"
    items.append(_item("revenue", "營收", light, basis))

    # 6 風險（多面向取最弱）
    parts, lights = [], []
    if bias60_pct is not None:
        lights.append("佳" if abs(bias60_pct) <= 10
                      else "中" if abs(bias60_pct) <= 20 else "弱")
        parts.append(f"季線乖離 {bias60_pct:+.1f}%")
    if volatility_pct is not None:
        lights.append("佳" if volatility_pct <= 30
                      else "中" if volatility_pct <= 50 else "弱")
        parts.append(f"年化波動 {volatility_pct:.1f}%")
    if debt_ratio_pct is not None:
        lights.append("佳" if debt_ratio_pct <= 50
                      else "中" if debt_ratio_pct <= 70 else "弱")
        parts.append(f"負債比 {debt_ratio_pct:.1f}%")
    if lights:
        light = min(lights, key=lambda x: _ORDER[x])
        basis = "；".join(parts) + "（取最弱面向）"
    else:
        light, basis = "資料不足", "乖離/波動/負債比皆缺項"
    items.append(_item("risk", "風險", light, basis))

    return {
        "items": items,
        "counts": {k: sum(1 for i in items if i["light"] == k)
                   for k in ("佳", "中", "弱", "資料不足")},
        "disclaimer": "六項體檢為狀態描述（規則見模組說明），非買賣訊號、"
                      "不合成總分；缺項明示不以中性值冒充。",
    }
