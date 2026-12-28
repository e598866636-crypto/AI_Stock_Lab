# -*- coding: utf-8 -*-
"""Evidence-first long-term compounder / 100-bagger research helpers.

This module does not fetch or invent financial data. All facts and scenario
assumptions must be supplied by the researcher. A score is a transparent
screening aid, not a probability forecast or a buy recommendation.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from math import isfinite
from typing import Any, Dict, Iterable, Optional

ENGINE_VERSION = "2.9.15"

# The score weights sum to 100. Missing data receives no points and reduces
# coverage; it is never silently filled with a neutral score.
WEIGHTS = {
    "revenue_growth": 20.0,
    "gross_margin": 12.0,
    "operating_margin": 10.0,
    "roic": 12.0,
    "free_cash_flow": 12.0,
    "balance_sheet": 12.0,
    "share_dilution": 8.0,
    "valuation_asymmetry": 14.0,
}

def _text(value: Any) -> str:
    """Normalize text imported from CSV/Excel-like sources without turning NaN into 'nan'."""
    if value is None:
        return ""
    if isinstance(value, float) and not isfinite(value):
        return ""
    text = str(value).strip()
    if text.lower() in {"nan", "none", "nat", "<na>"}:
        return ""
    return text


def _number(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = value.strip().replace(",", "").replace("%", "")
        if not value:
            return None
    try:
        out = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return out if isfinite(out) else None


def _score_by_threshold(value: Optional[float], thresholds: Iterable[tuple[float, float]]) -> Optional[float]:
    if value is None:
        return None
    score = 0.0
    for lower, points in thresholds:
        if value >= lower:
            score = points
        else:
            break
    return score


def _bound(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _scenario(
    revenue_twd_mn: float,
    market_cap_twd_mn: float,
    share_change_3y_pct: float,
    cagr_pct: float,
    net_margin_pct: float,
    terminal_pe: float,
    years: int,
) -> Dict[str, Any]:
    revenue_growth_factor = (1.0 + cagr_pct / 100.0) ** years
    future_revenue = revenue_twd_mn * revenue_growth_factor
    future_net_income = future_revenue * (net_margin_pct / 100.0)

    # A P/E-based equity value is not meaningful when terminal earnings are
    # non-positive. Mark that scenario N/A rather than silently turning it into
    # a zero-price target. Base margin is validated positive below.
    valuation_applicable = net_margin_pct > 0 and future_net_income > 0

    # This is an explicit forward assumption, not a blind extrapolation of past
    # dilution. Share-count change is compounded in three-year blocks.
    three_year_factor = max(0.05, 1.0 + share_change_3y_pct / 100.0)
    future_share_factor = three_year_factor ** (years / 3.0)
    if valuation_applicable:
        future_equity_value = future_net_income * terminal_pe
        market_cap_multiple = future_equity_value / market_cap_twd_mn
        per_share_multiple = market_cap_multiple / future_share_factor
        implied_cagr = (per_share_multiple ** (1.0 / years) - 1.0) * 100.0 if per_share_multiple > 0 else -100.0
    else:
        future_equity_value = None
        market_cap_multiple = None
        per_share_multiple = None
        implied_cagr = None
    return {
        "years": years,
        "revenue_cagr_pct": cagr_pct,
        "net_margin_pct": net_margin_pct,
        "terminal_pe": terminal_pe,
        "valuation_applicable": valuation_applicable,
        "future_revenue_twd_mn": future_revenue,
        "future_net_income_twd_mn": future_net_income,
        "future_equity_value_twd_mn": future_equity_value,
        "future_share_factor": future_share_factor,
        "market_cap_multiple": market_cap_multiple,
        "per_share_multiple": per_share_multiple,
        "implied_annualized_return_pct": implied_cagr,
    }


def evaluate_candidate(facts: Dict[str, Any], assumptions: Dict[str, Any], source_verified: bool = False) -> Dict[str, Any]:
    """Score supplied company facts and calculate bear/base/bull valuation scenarios.

    `market_cap_twd_mn` and `revenue_twd_mn` must both be in TWD millions.
    `share_count_change_3y_pct` means total share-count change over the past
    three years; negative values represent net share-count reductions. Scenarios
    use a separate forecast share-count change assumption rather than blindly
    extending historical dilution. Scenario outputs depend on user assumptions.
    """
    cleaned_facts = dict(facts or {})
    cleaned_assumptions = dict(assumptions or {})
    errors: list[str] = []
    warnings: list[str] = []

    ticker = _text(cleaned_facts.get("ticker")).upper()
    company_name = _text(cleaned_facts.get("company_name"))
    if not ticker:
        errors.append("必須輸入股票代碼。")
    if not company_name:
        errors.append("必須輸入公司名稱或研究標的名稱。")

    numeric_fields = (
        "market_cap_twd_mn", "revenue_twd_mn", "revenue_cagr_3y_pct",
        "gross_margin_pct", "operating_margin_pct", "roic_pct",
        "fcf_positive_years_3y", "share_count_change_3y_pct", "net_debt_to_ebitda",
    )
    values = {key: _number(cleaned_facts.get(key)) for key in numeric_fields}
    assumption_fields = (
        "base_revenue_cagr_pct", "base_net_margin_pct", "terminal_pe", "horizon_years",
        "forecast_share_count_change_3y_pct",
    )
    av = {key: _number(cleaned_assumptions.get(key)) for key in assumption_fields}

    if values["market_cap_twd_mn"] is None or values["market_cap_twd_mn"] <= 0:
        errors.append("目前市值必須是大於 0 的有效數字。")
    if values["revenue_twd_mn"] is None or values["revenue_twd_mn"] <= 0:
        errors.append("最近年度營收必須是大於 0 的有效數字。")
    if values["share_count_change_3y_pct"] is None:
        errors.append("近三年股數變化必須填寫；若確認未變動請填 0，因為股數稀釋會影響每股報酬倍數。")

    bound_rules = {
        "revenue_cagr_3y_pct": (-95, 500, "近三年營收 CAGR"),
        "gross_margin_pct": (-100, 100, "毛利率"),
        "operating_margin_pct": (-200, 100, "營業利益率"),
        "roic_pct": (-200, 200, "ROIC"),
        "share_count_change_3y_pct": (-95, 1000, "近三年股數變化"),
        "net_debt_to_ebitda": (-100, 100, "淨負債／EBITDA"),
    }
    for key, (lo, hi, label) in bound_rules.items():
        v = values.get(key)
        if v is not None and not lo <= v <= hi:
            errors.append(f"{label}超出合理輸入檢查範圍（{lo} 至 {hi}）；請核對單位與來源。")
    fcf_years = values.get("fcf_positive_years_3y")
    if fcf_years is not None and (fcf_years < 0 or fcf_years > 3 or int(fcf_years) != fcf_years):
        errors.append("近三年自由現金流為正的年份必須填 0 至 3 的整數。")

    if av["base_revenue_cagr_pct"] is None or not -95 <= av["base_revenue_cagr_pct"] <= 200:
        errors.append("基準情境營收 CAGR 必須介於 -95% 至 200%。")
    if av["base_net_margin_pct"] is None or not 0.1 <= av["base_net_margin_pct"] <= 80:
        errors.append("基準情境終值淨利率必須大於 0%，最高 80%；本模型使用 P/E，無法合理估算持續虧損企業的終值。")
    if av["terminal_pe"] is None or not 1 <= av["terminal_pe"] <= 200:
        errors.append("終值本益比必須介於 1 至 200 倍。")
    if av["horizon_years"] is None or int(av["horizon_years"]) != av["horizon_years"] or not 3 <= av["horizon_years"] <= 30:
        errors.append("研究年限必須為 3 至 30 年的整數。")
    if av["forecast_share_count_change_3y_pct"] is None or not -95 <= av["forecast_share_count_change_3y_pct"] <= 1000:
        errors.append("未來每三年股數變化假設必須介於 -95% 至 1000%；若假設股數不變請填 0。")

    if errors:
        return {
            "valid": False, "ticker": ticker, "company_name": company_name,
            "errors": errors, "warnings": warnings, "engine_version": ENGINE_VERSION,
        }

    market_cap = float(values["market_cap_twd_mn"])
    revenue = float(values["revenue_twd_mn"])
    years = int(av["horizon_years"])
    base_cagr = float(av["base_revenue_cagr_pct"])
    base_margin = float(av["base_net_margin_pct"])
    base_pe = float(av["terminal_pe"])
    share_change = float(values["share_count_change_3y_pct"])

    score_items: Dict[str, Dict[str, Any]] = {}
    score_items["revenue_growth"] = {
        "label": "近三年營收成長", "weight": WEIGHTS["revenue_growth"],
        "value": values["revenue_cagr_3y_pct"],
        "points": _score_by_threshold(values["revenue_cagr_3y_pct"], [(-100, 0), (0, 4), (5, 8), (10, 12), (20, 16), (30, 20)]),
        "unit": "% CAGR",
    }
    score_items["gross_margin"] = {
        "label": "毛利結構", "weight": WEIGHTS["gross_margin"],
        "value": values["gross_margin_pct"],
        "points": _score_by_threshold(values["gross_margin_pct"], [(-100, 0), (10, 2), (20, 5), (30, 8), (40, 10), (60, 12)]),
        "unit": "%",
    }
    score_items["operating_margin"] = {
        "label": "營業利益率", "weight": WEIGHTS["operating_margin"],
        "value": values["operating_margin_pct"],
        "points": _score_by_threshold(values["operating_margin_pct"], [(-200, 0), (-5, 1), (0, 3), (5, 5), (10, 7), (20, 10)]),
        "unit": "%",
    }
    score_items["roic"] = {
        "label": "投入資本報酬率 ROIC", "weight": WEIGHTS["roic"],
        "value": values["roic_pct"],
        "points": _score_by_threshold(values["roic_pct"], [(-200, 0), (0, 2), (5, 5), (10, 8), (15, 11), (20, 12)]),
        "unit": "%",
    }
    fcf_value = values["fcf_positive_years_3y"]
    score_items["free_cash_flow"] = {
        "label": "自由現金流持續性", "weight": WEIGHTS["free_cash_flow"],
        "value": fcf_value, "points": None if fcf_value is None else {0: 0, 1: 4, 2: 8, 3: 12}[int(fcf_value)],
        "unit": "近三年正現金流年份",
    }
    debt = values["net_debt_to_ebitda"]
    score_items["balance_sheet"] = {
        "label": "資產負債表韌性", "weight": WEIGHTS["balance_sheet"],
        "value": debt,
        "points": None if debt is None else _score_by_threshold(debt, [(-100, 12), (0, 10), (1, 8), (2, 5), (3, 2), (5, 0)]),
        "unit": "倍淨負債／EBITDA（負值可能代表淨現金）",
    }
    score_items["share_dilution"] = {
        "label": "股數稀釋控制", "weight": WEIGHTS["share_dilution"],
        "value": share_change,
        "points": _score_by_threshold(share_change, [(-95, 8), (-10, 8), (0, 7), (5, 5), (15, 3), (30, 1), (50, 0)]),
        "unit": "% 股數變化／三年",
    }

    forecast_share_change = float(av["forecast_share_count_change_3y_pct"])
    bear = _scenario(revenue, market_cap, forecast_share_change, _bound(base_cagr - 10, -95, 200), _bound(base_margin - 5, -100, 80), max(1.0, base_pe * 0.7), years)
    base = _scenario(revenue, market_cap, forecast_share_change, base_cagr, base_margin, base_pe, years)
    bull = _scenario(revenue, market_cap, forecast_share_change, _bound(base_cagr + 10, -95, 200), _bound(base_margin + 5, -100, 80), min(200.0, base_pe * 1.2), years)
    scenario_points = _score_by_threshold(base["per_share_multiple"], [(0, 0), (1, 2), (3, 4), (5, 6), (10, 9), (30, 12), (100, 14)])
    score_items["valuation_asymmetry"] = {
        "label": "基準估值情境的潛在倍數", "weight": WEIGHTS["valuation_asymmetry"],
        "value": base["per_share_multiple"], "points": scenario_points,
        "unit": "倍（由使用者假設推算，非預測）",
    }

    scored_weight = sum(item["weight"] for item in score_items.values() if item["points"] is not None)
    raw_score = sum(float(item["points"] or 0.0) for item in score_items.values())
    coverage_pct = scored_weight  # weights total 100; each available dimension contributes its weight.
    missing_dims = [item["label"] for item in score_items.values() if item["points"] is None]
    source_date = _text(cleaned_facts.get("source_date"))
    available_date = _text(cleaned_facts.get("available_date"))
    as_of_date = _text(cleaned_facts.get("as_of_date")) or date.today().isoformat()
    source_type = _text(cleaned_facts.get("source_type")) or "未註明"
    parsed_available = None
    parsed_as_of = None
    if available_date:
        try:
            parsed_available = date.fromisoformat(available_date)
        except ValueError:
            errors.append("資料公開日期必須使用 YYYY-MM-DD 格式。")
    if as_of_date:
        try:
            parsed_as_of = date.fromisoformat(as_of_date)
        except ValueError:
            errors.append("研究基準日期必須使用 YYYY-MM-DD 格式。")
    if parsed_available and parsed_as_of and parsed_available > parsed_as_of:
        errors.append("資料公開日期晚於研究基準日期，可能使用了當時尚不可取得的資訊；已拒絕此案例。")
    source_age_days = (parsed_as_of - parsed_available).days if parsed_available and parsed_as_of else None
    if errors:
        return {
            "valid": False, "ticker": ticker, "company_name": company_name,
            "errors": errors, "warnings": warnings, "engine_version": ENGINE_VERSION,
        }
    if not source_date:
        warnings.append("尚未填寫財報期別，無法確認數字對應的報告期間。")
    if not parsed_available:
        warnings.append("未填寫可驗證的資料公開日期，無法確認資訊在研究基準日是否已可取得。")
    elif source_age_days is not None and source_age_days > 550:
        warnings.append(f"資料公開日期距研究基準日 {source_age_days} 天，超過 550 天新鮮度門檻；即使數字曾經核對，也應更新財報後再視為有效證據。")
    source_verified_effective = bool(source_verified) and source_type not in {"自行估計／尚未核實", "未註明", ""}
    if not source_verified_effective:
        warnings.append("尚未完成原始財報／公開資料核對，或來源類型標記為自行估計；目前只能視為未驗證研究草稿。")
    if missing_dims:
        warnings.append("以下維度缺資料，未填中性分數：「" + "、".join(missing_dims) + "」。")
    if base["per_share_multiple"] >= 100:
        warnings.append("基準情境數學上達到 100 倍；結果高度依賴成長、利潤率、終值估值與股數假設，不能解讀為百倍機率。")
    elif bull["per_share_multiple"] is not None and bull["per_share_multiple"] >= 100:
        warnings.append("僅樂觀情境達到 100 倍；應把它視為需要大量假設成立的尾端情境。")
    if not bear["valuation_applicable"]:
        warnings.append("熊市情境的終值淨利率不為正；P/E 法在該情境不適用，因此不輸出虛假的零價值目標。")
    if values["operating_margin_pct"] is not None and values["operating_margin_pct"] < 0:
        warnings.append("目前營業利益率為負；應特別檢查現金消耗、融資需求與未來稀釋風險。")
    if share_change > 20:
        warnings.append("過去三年股數增加超過 20%；請查核增資、可轉債、員工股權與稀釋後每股價值。")
    historic_cagr = values["revenue_cagr_3y_pct"]
    if historic_cagr is not None and base_cagr - historic_cagr >= 15:
        warnings.append(f"基準情境營收 CAGR（{base_cagr:.1f}%）比近三年歷史 CAGR（{historic_cagr:.1f}%）高至少 15 個百分點；請指出新增產能、產品週期或市場擴張等證據。")
    revenue_to_market_cap = revenue / market_cap
    if revenue_to_market_cap > 5 or revenue_to_market_cap < 0.001:
        warnings.append("營收／市值比例極端，可能是單位不一致或企業商業模式特殊；請再次核對市值與營收的幣別、單位及日期。")

    evidence_complete = (
        coverage_pct >= 85.0 and bool(source_date) and bool(parsed_available)
        and bool(parsed_as_of) and source_age_days is not None and source_age_days <= 550
        and source_verified_effective
    )
    if not evidence_complete:
        classification = "證據不足／待核實"
        classification_code = "NEEDS_EVIDENCE"
    elif raw_score >= 75:
        classification = "高潛力研究候選"
        classification_code = "HIGH_POTENTIAL_RESEARCH"
    elif raw_score >= 60:
        classification = "成長候選／持續追蹤"
        classification_code = "GROWTH_CANDIDATE"
    elif raw_score >= 45:
        classification = "觀察候選"
        classification_code = "WATCH"
    else:
        classification = "目前證據較弱"
        classification_code = "WEAK_EVIDENCE"

    target_multiples = []
    for target in (5, 10, 100):
        needed_cagr = (target ** (1.0 / years) - 1.0) * 100.0
        # For a per-share target multiple, future total equity value must also
        # cover the assumed increase/reduction in share count.
        required_equity_value = target * market_cap * base["future_share_factor"]
        required_net_income = required_equity_value / base_pe
        required_revenue = required_net_income / (base_margin / 100.0)
        revenue_multiple_needed = required_revenue / revenue
        required_revenue_cagr = (revenue_multiple_needed ** (1.0 / years) - 1.0) * 100.0 if revenue_multiple_needed > 0 else None
        target_multiples.append({
            "target_multiple": target, "years": years, "required_cagr_pct": needed_cagr,
            "required_equity_value_twd_mn": required_equity_value,
            "required_net_income_twd_mn": required_net_income,
            "required_revenue_twd_mn": required_revenue,
            "revenue_multiple_needed": revenue_multiple_needed,
            "required_revenue_cagr_pct": required_revenue_cagr,
        })

    return {
        "valid": True,
        "engine_version": ENGINE_VERSION,
        "evaluated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "ticker": ticker,
        "company_name": company_name,
        "source_date": source_date or None,
        "available_date": parsed_available.isoformat() if parsed_available else None,
        "as_of_date": parsed_as_of.isoformat() if parsed_as_of else None,
        "source_age_days": source_age_days,
        "source_type": source_type,
        "source_verified": source_verified_effective,
        "facts": {**{k: v for k, v in values.items()}, "market_cap_twd_mn": market_cap, "revenue_twd_mn": revenue},
        "assumptions": {**av, "horizon_years": years},
        "score": round(raw_score, 2),
        "coverage_pct": round(coverage_pct, 2),
        "missing_dimensions": missing_dims,
        "classification": classification,
        "classification_code": classification_code,
        "evidence_complete": evidence_complete,
        "score_breakdown": score_items,
        "scenarios": {"bear": bear, "base": base, "bull": bull},
        "required_cagr": target_multiples,
        "warnings": warnings,
        "disclosure": (
            "研究篩選工具，不是長期複利預測或投資建議。分數不是機率；情境估值由輸入假設推算。"
            "公司財報、股數、來源期別需由使用者核對，歷史資料不保證未來報酬。"
        ),
    }
