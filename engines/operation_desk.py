# -*- coding: utf-8 -*-
"""Anna 策略候選：Anna 從台股挑選四種週期候選（狀態描述、無獲利保證）。

週期與判準（依 TQAI 因子研究證據）：
- 波段（2-8 週）：trend_score>=70、站上季線、mom60>0，乖離季線不過大。
  中期趨勢因子是 TQAI 唯一有弱正向證據的訊號（20 日 IC 約 0.05-0.09）。
- 長線（6 個月+）：trend_score 高、mom60 強、價格站上季線且回檔不破，
  以趨勢延續為前提，分批布局、季線為失效線。
- 短線（1-5 日）：盤中強勢（MIS 漲幅、量能），高風險、證據弱，
  只列觀察並明示追價風險。
- 隔日沖：盤中漲幅與量能極端者，風險最高，TQAI 無證據支持其期望值，
  明示可能隔日跳空虧損，僅供紀律交易者參考。

v2.9.60 過濾（把原 docstring 承諾但未實作的條件落實；門檻見下方常數）：
量能（短線/隔日沖）、乖離季線（波段上限、長線不破季線）、流動性
（近20日均量與均成交金額，四週期皆套）、近漲停不追（短線/隔日沖，
2026-12-21 首批教訓：追近漲停的研華/敦陽科參考停損，2 勝 2 敗）。
scan 列完全缺對應欄位時該項標「未驗證」放行（相容舊快取/舊呼叫端），
理由中明示，不冒充已通過；但欄位存在而值缺漏/0（生產 scan 均量
算不出，如 4804 流動性未驗證）視為未驗證並排除，不放行。
近漲停不追四週期皆套（有盤中報價時；波段/長線亦不追當日近漲停，
補抓盤中價後須重篩、不得只貼價）。被排除者可用
select_picks(return_excluded=True) 取得。
機率為公式估計未校準；最終交易由使用者執行，不自動下單。
"""
from __future__ import annotations

HORIZONS = ["短線", "隔日沖", "波段", "長線"]

# 機率欄位標示（供 UI 共用，避免各處文案漂移）
PROBABILITY_LABEL = "公式估計未校準"

# --- v2.9.60 過濾門檻（經驗法則，非官方標準；調整時同步改測試）---
# 近漲停不追：台股漲跌幅上限 10%，當日漲幅 >=9% 視為近漲停，
# 隔日跳空/開高走低風險最高（12/21 教訓）；或距漲停價 <1%（若報價有漲停價）。
LOGIC_VERSION = 119  # v2.11.8 熱重載守衛
NEAR_LIMIT_UP_PCT = 9.0
NEAR_LIMIT_UP_GAP_PCT = 1.0
# 波段乖離季線上限：乖離 >25% 代表短中期漲幅已透支、回測季線距離大，
# 波段進場的參考停損距離不划算，排除等回檔（trend_score 對乖離只 clip 到 +20，
# 分數本身擋不住過熱，故需獨立過濾）。
SWING_MAX_BIAS60_PCT = 25.0
# 長線回檔不破季線：乖離季線須 >=0（收盤站上季線），跌破即趨勢前提失效。
LONG_MIN_BIAS60_PCT = 0.0
# 量能：近5日均量/其前20日均量（scan「量能倍數5對20」，完整交易日、
# 不受盤中時點影響）。短線需溫和放大 >=1.2 倍；隔日沖風險最高，
# 要求更明確的量能確認 >=1.5 倍。盤中累計量若已達近20日均量 1.0 倍
# （intraday volume_lots 對 scan 均量），亦視為量能配合。
SHORT_MIN_VOLUME_RATIO = 1.2
OVERNIGHT_MIN_VOLUME_RATIO = 1.5
INTRADAY_VOLUME_RATIO_PASS = 1.0
# 流動性：近20日均成交金額 >= NT$5,000 萬，與 risk_engine 既有
# 「<5,000 萬流動性偏低」經驗門檻一致；且近20日均量 >=300 張，
# 避免高價股金額夠但張數太少、買賣價差與滑價過大。低流動性
# 「進得去、出不來」，參考停損/停利執行本身即風險，四週期皆排除。
MIN_AVG_TRADING_VALUE_20D_NTD = 50_000_000
MIN_AVG_VOLUME_20D_LOTS = 300

RISK_RULES = [
    "單檔部位上限：總資金 25%；隔日沖單檔上限 5%",
    "弱勢股（trend_score < 45 或跌破季線）不列入任何週期候選",
    f"近漲停不追：四週期當日漲幅 >= {NEAR_LIMIT_UP_PCT:.0f}%（或距漲停 < {NEAR_LIMIT_UP_GAP_PCT:.0f}%）排除",
    f"量能配合：短線近5日均量須達前20日均量 {SHORT_MIN_VOLUME_RATIO} 倍、隔日沖 {OVERNIGHT_MIN_VOLUME_RATIO} 倍（或盤中累計量已達20日均量）",
    f"乖離控管：波段乖離季線 > {SWING_MAX_BIAS60_PCT:.0f}% 排除等回檔；長線收盤跌破季線不列入",
    f"流動性：近20日均成交金額 < NT${MIN_AVG_TRADING_VALUE_20D_NTD/1e8:.1f} 億或均量 < {MIN_AVG_VOLUME_20D_LOTS} 張排除",
    "波段/長線失效線：收盤跌破季線或 score 跌破 45，計畫作廢",
    "短線/隔日沖：開盤跳空逾 3% 不追，參考停損當日執行不凹單",
    f"機率為{PROBABILITY_LABEL}；過去趨勢不保證未來獲利",
]


def _quote_time(q):
    d, t = str(q.get("date") or ""), q.get("time")
    if len(d) == 8 and d.isdigit():
        d = f"{d[:4]}-{d[4:6]}-{d[6:]}"
    return " ".join(x for x in (d, t) if x) or None


def _num(row, *keys):
    """依序取第一個非 None 且可轉 float 的欄位（相容中英欄名/舊列）。"""
    for k in keys:
        v = row.get(k)
        if v is None:
            continue
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if f == f:  # 擋 NaN
            return f
    return None


def _mom60(row):
    return _num(row, "60日漲幅%", "mom60%", "mom60_pct") or 0.0


def _bias60_pct(row):
    """乖離季線%：優先 scan 欄位，缺時以收盤/季線推算，皆缺回 None。"""
    bias = _num(row, "乖離季線%", "bias60_pct", "bias60%")
    if bias is not None:
        return bias
    close = _num(row, "收盤", "close", "price")
    sma60 = _num(row, "季線", "sma60", "sma_60")
    if close and sma60:
        return (close / sma60 - 1) * 100
    return None


def _liquidity(row):
    """回 (avg_volume_20d_lots, avg_trading_value_20d_ntd)，缺欄位為 None。

    scan「近20日均量」單位為股；列若直接給 *_lots 欄位則以張計。
    """
    lots = _num(row, "avg_volume_20d_lots", "近20日均量張")
    if lots is None:
        shares = _num(row, "近20日均量", "avg_volume_20d")
        lots = shares / 1000 if shares is not None else None
    value = _num(row, "近20日均成交金額", "avg_trading_value_20d",
                 "avg_trading_value_20d_ntd")
    # v2.9.63：0/負值是缺值占位，不得以「NT$0.00 億」呈現或當低流動性排除
    if lots is not None and lots <= 0:
        lots = None
    if value is not None and value <= 0:
        value = None
    return lots, value


def _volume_ratio(row, quote):
    """回 (scan量能倍數5對20, 盤中累計量/20日均量)，缺資料為 None。"""
    ratio = _num(row, "量能倍數5對20", "volume_ratio_5d_20d", "volume_ratio")
    intra = None
    lots, _value = _liquidity(row)
    vol_lots = _num(quote or {}, "volume_lots")
    if vol_lots is not None and lots:
        intra = vol_lots / lots
    return ratio, intra


def _check_filters(row, horizon, quote=None):
    """套用該週期過濾；回 (passed, notes, metrics, exclude_reason)。

    欄位缺漏的項目記「未驗證」放行（相容舊快取），不冒充已通過；
    欄位存在但不達門檻則排除並給明示理由。
    """
    notes, metrics = [], {}
    bias = _bias60_pct(row)
    metrics["bias60_pct"] = round(bias, 2) if bias is not None else None

    # 流動性（四週期）
    lots, value = _liquidity(row)
    metrics["avg_volume_20d_lots"] = round(lots, 1) if lots is not None else None
    metrics["avg_trading_value_20d_ntd"] = int(value) if value is not None else None
    _liq_keys = ("avg_volume_20d_lots", "近20日均量張", "近20日均量",
                 "avg_volume_20d", "近20日均成交金額",
                 "avg_trading_value_20d", "avg_trading_value_20d_ntd")
    if lots is None and value is None and any(k in row for k in _liq_keys):
        return False, notes, metrics, (
            "流動性未驗證排除：scan 均量/均額欄位存在但值缺漏或為 0，"
            "無法驗證流動性，不放行")
    if lots is None and value is None:
        notes.append("流動性未驗證（scan 缺均量/均額欄位）")
    else:
        if value is not None and value < MIN_AVG_TRADING_VALUE_20D_NTD:
            return False, notes, metrics, (
                f"低流動性排除：近20日均成交金額 NT${value/1e8:.2f} 億 "
                f"< NT${MIN_AVG_TRADING_VALUE_20D_NTD/1e8:.1f} 億")
        if lots is not None and lots < MIN_AVG_VOLUME_20D_LOTS:
            return False, notes, metrics, (
                f"低流動性排除：近20日均量 {lots:,.0f} 張 < {MIN_AVG_VOLUME_20D_LOTS} 張")
        liq = []
        if lots is not None:
            liq.append(f"近20日均量 {lots:,.0f} 張")
        if value is not None:
            liq.append(f"均成交金額 NT${value/1e8:.2f} 億")
        notes.append("流動性通過（" + "、".join(liq) + "）")

    if horizon in ("波段", "長線"):
        if bias is None:
            notes.append("乖離季線未驗證（scan 缺季線欄位）")
        elif horizon == "波段" and bias > SWING_MAX_BIAS60_PCT:
            return False, notes, metrics, (
                f"乖離過大排除：乖離季線 {bias:+.1f}% > {SWING_MAX_BIAS60_PCT:.0f}%，等回檔")
        elif horizon == "波段" and bias < LONG_MIN_BIAS60_PCT:
            return False, notes, metrics, f"跌破季線排除：乖離季線 {bias:+.1f}%"
        elif horizon == "長線" and bias < LONG_MIN_BIAS60_PCT:
            return False, notes, metrics, (
                f"回檔破季線排除：乖離季線 {bias:+.1f}%（長線須收盤站上季線）")
        else:
            notes.append(f"乖離季線 {bias:+.1f}% 通過")

    # 近漲停不追（12/21 教訓）：四週期皆套，有盤中報價即強制；
    # change_pct 缺漏時以盤中價/昨收推算，不因 None 放行近漲停者。
    pct = _num(quote or {}, "change_pct")
    price = _num(quote or {}, "price")
    prev_close = _num(quote or {}, "prev_close", "昨收")
    if pct is None and price and prev_close:
        pct = (price / prev_close - 1) * 100
    limit_up = _num(quote or {}, "limit_up", "up_limit", "漲停價")
    gap = (limit_up / price - 1) * 100 if limit_up and price else None
    metrics["change_pct"] = round(pct, 2) if pct is not None else None
    metrics["limit_up_gap_pct"] = round(gap, 2) if gap is not None else None
    if pct is not None and pct >= NEAR_LIMIT_UP_PCT:
        return False, notes, metrics, (
            f"近漲停不追：當日漲幅 {pct:+.1f}% >= {NEAR_LIMIT_UP_PCT:.0f}%")
    if gap is not None and gap < NEAR_LIMIT_UP_GAP_PCT:
        return False, notes, metrics, (
            f"近漲停不追：距漲停價僅 {gap:.1f}% < {NEAR_LIMIT_UP_GAP_PCT:.0f}%")
    if pct is not None:
        notes.append(f"非近漲停（當日 {pct:+.1f}%）")
    elif quote:
        notes.append("漲跌未驗證（盤中報價缺漲跌%與昨收）")

    if horizon in ("短線", "隔日沖"):
        # 量能配合
        ratio, intra = _volume_ratio(row, quote)
        metrics["volume_ratio_5d_20d"] = round(ratio, 2) if ratio is not None else None
        metrics["intraday_volume_ratio"] = round(intra, 2) if intra is not None else None
        need = SHORT_MIN_VOLUME_RATIO if horizon == "短線" else OVERNIGHT_MIN_VOLUME_RATIO
        if ratio is None and intra is None:
            notes.append("量能未驗證（scan 缺量能欄位）")
        elif (ratio is not None and ratio >= need) or \
                (intra is not None and intra >= INTRADAY_VOLUME_RATIO_PASS):
            shown = []
            if ratio is not None:
                shown.append(f"近5日均量為前20日 {ratio:.2f} 倍")
            if intra is not None:
                shown.append(f"盤中累計量為20日均量 {intra:.2f} 倍")
            notes.append("量能通過（" + "、".join(shown) + "）")
        elif ratio is not None:
            return False, notes, metrics, (
                f"量能不足排除：近5日均量為前20日 {ratio:.2f} 倍 < {need} 倍")
        else:
            # 只有盤中累計量且未達均量：盤中時點未收盤，不能據此判量能不足
            notes.append(f"量能未驗證（盤中累計量為20日均量 {intra:.2f} 倍，scan 缺5日倍數）")
    return True, notes, metrics, None


# 進場/參考停損/目標以「顯示價格」為錨的比例（盤中價優先，快取收盤次之）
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
                if pk["change_pct"] is None and q.get("prev_close"):
                    pk["change_pct"] = round(
                        (q["price"] / q["prev_close"] - 1) * 100, 2)
                pk["quote_time"] = _quote_time(q)
                pk["price_source"] = f"MIS 盤中價 {pk['quote_time'] or ''}".strip()
            else:
                pk["price"] = pk.get("cached_close")
                pk["change_pct"] = None
                pk["quote_time"] = None
                _cd = pk.get('cached_date')
                pk["price_source"] = f"快取收盤 {_cd if _cd and str(_cd).lower() not in {'nan','none','nat'} else '日期未知'}（非即時）"
            _anchor_levels(pk)
    return picks


def _pick(row, horizon, rationale, invalidation, prob, notes, metrics):
    if notes:
        rationale = rationale + "｜過濾：" + "；".join(notes)
    return {"horizon": horizon, "code": row.get("代號") or row.get("code"),
            "name": row.get("名稱") or row.get("name", ""),
            "price": None, "change_pct": None, "quote_time": None,
            "price_source": "未定價",
            "cached_close": row.get("收盤") or row.get("close") or row.get("price"),
            "cached_date": row.get("日期") or row.get("date"),
            "trend_score": row.get("trend_score"),
            "rationale": rationale, "entry_zone": "", "stop": "", "target": "",
            "invalidation": invalidation, "probability": prob,
            "probability_note": PROBABILITY_LABEL,
            "filter_notes": notes, "filters": metrics}


def select_picks(scan_rows: list[dict], intraday: dict | None = None,
                 top_n: int = 5, return_excluded: bool = False):
    """scan_rows: scan_cached_strength 結果 dict 清單（代號/名稱/收盤/
    trend_score/60日漲幅%/狀態，及季線/乖離季線%/近20日均量/
    近20日均成交金額/量能倍數5對20）。intraday: {code: MIS quote}。
    回傳 {horizon: [pick,...]}；return_excluded=True 時回 (picks, excluded)，
    excluded 為 [{horizon, code, name, reason}] 明示排除理由。
    過濾在取 top_n 前套用，被排除者由次名遞補、不硬湊。"""
    intraday = intraday or {}
    rows = [r for r in scan_rows if r.get("trend_score") is not None]
    strong = [r for r in rows if r["trend_score"] >= 70 and _mom60(r) > 0]
    strong.sort(key=lambda r: r["trend_score"], reverse=True)
    excluded = []

    def build(candidates, horizon, rationale_fn, invalidation, prob):
        picks = []
        for r, q in candidates:
            if len(picks) >= top_n:
                break
            ok, notes, metrics, reason = _check_filters(r, horizon, q)
            if not ok:
                excluded.append({"horizon": horizon,
                                 "code": r.get("代號") or r.get("code"),
                                 "name": r.get("名稱") or r.get("name", ""),
                                 "reason": reason})
                continue
            picks.append(_pick(r, horizon, rationale_fn(r, q), invalidation,
                               prob, notes, metrics))
        return picks

    swing = build([(r, intraday.get(r.get("代號") or r.get("code"))) for r in strong], "波段",
                  lambda r, q: f"trend_score {r['trend_score']:.0f} 強勢、mom60 {_mom60(r):+.1f}%，中期趨勢延續",
                  "score 跌破 45 或跌破季線", f"約 55-60%（{PROBABILITY_LABEL}）")
    long_term = build([(r, intraday.get(r.get("代號") or r.get("code")))
                       for r in sorted(strong, key=_mom60, reverse=True)], "長線",
                      lambda r, q: f"trend_score {r['trend_score']:.0f}、mom60 {_mom60(r):+.1f}%，長趨勢向上",
                      "跌破季線且月線下彎", f"約 55%（{PROBABILITY_LABEL}）")

    def intraday_rank(min_pct):
        cand = []
        for r in rows:
            q = intraday.get(r.get("代號") or r.get("code"))
            if q and q.get("change_pct") is not None and q["change_pct"] >= min_pct \
                    and r["trend_score"] >= 45:
                cand.append((q["change_pct"], r, q))
        cand.sort(reverse=True, key=lambda x: x[0])
        return [(r, q) for _pct, r, q in cand]

    short = build(intraday_rank(2.0), "短線",
                  lambda r, q: f"盤中 {q['change_pct']:+.1f}%、trend_score {r['trend_score']:.0f}，短線動能強（證據弱、高風險）",
                  "量縮跌破月線", f"約 50%（{PROBABILITY_LABEL}）")
    overnight = build(intraday_rank(4.0), "隔日沖",
                      lambda r, q: f"盤中 {q['change_pct']:+.1f}% 強勢收高（風險最高、可能隔日跳空虧損）",
                      "尾盤翻黑或量能急縮", f"約 45-50%（{PROBABILITY_LABEL}）")
    picks = attach_intraday_prices(
        {"短線": short, "隔日沖": overnight, "波段": swing, "長線": long_term}, intraday)
    return (picks, excluded) if return_excluded else picks
