"""engines/dividend_card.py — 股利品質卡與填息推算（v2.9.95）。

純函數、原創實作，只用官方快照欄位（殖利率、除權息預告現金股利/
除息日）與收盤價推算，缺項明示不編造：

- 殖利率：官方 dividend_yield_pct 優先；缺時以現金股利÷收盤推算並標口徑。
- 填息所需漲幅：除息參考價＝收盤－現金股利，填息需漲
  cash/(close-cash)（%）；close<=cash 或缺現金股利時不計算。
- 配息率：cash ÷ EPS TTM（近四季）；官方累計 EPS（YTD）口徑不同，
  絕不用於配息率，僅有 YTD 時明示缺項。
- 品質標籤規則（殖利率水準，狀態描述非買賣訊號）：
  >=5% 高、3%–5% 中、<3% 低、無殖利率資料不足。
- 歷史填息天數：無官方歷史來源，明示不編造。
"""
import math

LOGIC_VERSION = 98  # v2.9.98 t187ap45 真實欄位/除息日缺項明示

_FILL_HISTORY_NOTE = "歷史填息天數：無官方歷史來源，不編造。"


def _num(value):
    try:
        if value in (None, "", "-", "--"):
            return None
        out = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(out) or math.isinf(out) else out


def _quality_label(yield_pct):
    if yield_pct is None:
        return "資料不足"
    if yield_pct >= 5:
        return "高"
    if yield_pct >= 3:
        return "中"
    return "低"


def build_dividend_card(official, close) -> dict:
    """組股利品質卡。

    official：官方基本面 dict（可含 dividend_yield_pct、
    exdividend_forecast=[{ex_date, kind, cash_dividend, ...}]，
    或直接 cash_dividend/ex_date）；eps_ttm 須由呼叫端以近四季口徑
    傳入（official 內的 eps_ytd/eps_basic_cumulative 不會被使用）。
    close：最新收盤（標日期由呼叫端負責）。
    """
    official = official or {}
    close = _num(close)
    forecast = official.get("exdividend_forecast") or []
    # 取最近一筆有現金股利的預告；全無則取第一筆（可能只有除權）
    chosen = next((e for e in forecast
                   if _num((e or {}).get("cash_dividend")) is not None),
                  forecast[0] if forecast else {})
    cash = _num(official.get("cash_dividend"))
    cash_basis = "除權息預告現金股利" if cash is not None else None
    if cash is None:
        cash = _num((chosen or {}).get("cash_dividend"))
        if cash is not None:
            cash_basis = "除權息預告現金股利（TWSE TWT48U_ALL）"
    if cash is None:
        # v2.9.97：預告窗外以官方股利分派情形補（標年度/期別）
        cash = _num(official.get("cash_dividend_policy"))
        if cash is not None:
            cash_basis = (f"官方股利分派情形 t187ap45（股利年度 "
                          f"{official.get('dividend_year') or '缺項'} "
                          f"{official.get('dividend_period') or ''}，"
                          "非除息預告，填息推算僅供參考）")
    ex_date = (official.get("ex_date") or (chosen or {}).get("ex_date")
               or official.get("ex_date_policy"))
    # 官方預告日期為民國 yyyymmdd，另給西元 ISO 供顯示（解析失敗留 None）
    try:
        from engines.event_calendar import parse_event_date as _parse_date
        _parsed = _parse_date(ex_date)
        ex_date_iso = _parsed.isoformat() if _parsed else None
    except Exception:
        ex_date_iso = None
    kind = (chosen or {}).get("kind")

    missing = []
    yield_pct = _num(official.get("dividend_yield_pct"))
    yield_basis = "官方殖利率（TWSE/TPEx 估值快照）" if yield_pct is not None else None
    if yield_pct is None and cash is not None and close:
        yield_pct = round(cash / close * 100, 2)
        yield_basis = "推算：現金股利 ÷ 收盤價（官方殖利率缺項）"
    if yield_pct is None:
        missing.append("殖利率缺項（官方快照無值且無現金股利可推算）")

    fill_pct = ex_ref_price = None
    if cash is None:
        missing.append("現金股利缺項（除權息預告無現金股利或尚未公告），"
                       "填息推算不計算")
    elif close is None:
        missing.append("收盤價缺項，填息推算不計算")
    elif close <= cash:
        missing.append("收盤價不高於現金股利，除息參考價不成立，填息推算不計算")
    else:
        ex_ref_price = round(close - cash, 2)
        fill_pct = round(cash / (close - cash) * 100, 2)

    if cash is not None and not ex_date:
        # t187ap45 無除息日欄、TWT48U 預告窗外亦無此檔時，官方確無
        # 可顯示日期：明示缺項原因，不以董事會分派日冒充除息日。
        missing.append("除息日缺項：股利分派情形 t187ap45 無除息日欄，"
                       "除權息預告亦未提供此檔，官方無可顯示日期，不編造")
    eps_ttm = _num(official.get("eps_ttm"))
    payout_pct = None
    if cash is not None and eps_ttm is not None and eps_ttm > 0:
        payout_pct = round(cash / eps_ttm * 100, 1)
    elif cash is not None:
        missing.append("配息率缺項：無近四季 EPS（TTM）；官方累計 EPS（YTD）"
                       "口徑不同，不用於配息率")

    return {
        "dividend_yield_pct": yield_pct,
        "yield_basis": yield_basis,
        "cash_dividend": cash,
        "cash_dividend_basis": cash_basis,
        "ex_date": ex_date,
        "ex_date_iso": ex_date_iso,
        "kind": kind,
        "close": close,
        "ex_reference_price": ex_ref_price,
        "fill_gain_pct": fill_pct,
        "fill_basis": ("填息所需漲幅＝現金股利 ÷（收盤－現金股利）；"
                       "除息參考價＝收盤－現金股利（未計稅費與除權）"
                       if fill_pct is not None else None),
        "payout_ratio_pct": payout_pct,
        "payout_basis": ("配息率＝現金股利 ÷ EPS（近四季 TTM）"
                         if payout_pct is not None else None),
        "quality_label": _quality_label(yield_pct),
        "quality_rule": "品質標籤規則：殖利率 ≥5% 高、3%–5% 中、<3% 低"
                        "（水準描述，非買賣訊號）",
        "missing": missing,
        "notes": [_FILL_HISTORY_NOTE],
    }
