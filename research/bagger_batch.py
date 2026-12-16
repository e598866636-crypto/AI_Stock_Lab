# -*- coding: utf-8 -*-
"""Validated CSV batch ingestion for the 100-bagger research lab."""
from __future__ import annotations
from typing import Any, Dict, List
import pandas as pd
from research.bagger_engine import evaluate_candidate

TEMPLATE_COLUMNS = (
    "ticker", "company_name", "market_cap_twd_mn", "revenue_twd_mn", "revenue_cagr_3y_pct",
    "gross_margin_pct", "operating_margin_pct", "roic_pct", "fcf_positive_years_3y",
    "net_debt_to_ebitda", "share_count_change_3y_pct", "source_date", "available_date", "as_of_date",
    "source_type", "source_verified", "base_revenue_cagr_pct", "base_net_margin_pct", "terminal_pe",
    "forecast_share_count_change_3y_pct", "horizon_years",
)

REQUIRED_COLUMNS = frozenset({
    "ticker", "company_name", "market_cap_twd_mn", "revenue_twd_mn",
    "share_count_change_3y_pct", "base_revenue_cagr_pct", "base_net_margin_pct", "terminal_pe",
    "forecast_share_count_change_3y_pct", "horizon_years",
})

FACT_FIELDS = (
    "ticker", "company_name", "market_cap_twd_mn", "revenue_twd_mn", "revenue_cagr_3y_pct",
    "gross_margin_pct", "operating_margin_pct", "roic_pct", "fcf_positive_years_3y",
    "net_debt_to_ebitda", "share_count_change_3y_pct", "source_date", "available_date", "as_of_date", "source_type",
)
ASSUMPTION_FIELDS = (
    "base_revenue_cagr_pct", "base_net_margin_pct", "terminal_pe", "forecast_share_count_change_3y_pct", "horizon_years",
)


def _is_checked(value: Any) -> bool:
    if value is None:
        return False
    try:
        if pd.isna(value):
            return False
    except (TypeError, ValueError):
        pass
    return str(value).strip().lower() in {"1", "true", "yes", "y", "是", "已核對", "verified"}


def evaluate_batch_frame(frame: pd.DataFrame, max_rows: int = 2000) -> Dict[str, Any]:
    """Evaluate each CSV row independently; missing optional columns remain unknown.

    Returns upload-level errors separately from per-row evaluation errors. No rows
    are saved automatically; caller must require an explicit user save action.
    """
    if not isinstance(frame, pd.DataFrame):
        return {"valid_upload": False, "errors": ["輸入不是 pandas DataFrame。"], "results": []}
    missing = sorted(REQUIRED_COLUMNS - set(frame.columns))
    if missing:
        return {"valid_upload": False, "errors": ["CSV 缺少必要欄位：" + "、".join(missing)], "results": []}
    if len(frame) > max_rows:
        return {"valid_upload": False, "errors": [f"單次最多處理 {max_rows:,} 列，請分批上傳。"], "results": []}
    if frame.empty:
        return {"valid_upload": False, "errors": ["CSV 沒有資料列。"], "results": []}

    results: List[Dict[str, Any]] = []
    for index, row in frame.iterrows():
        row_data = row.to_dict()
        facts = {key: row_data.get(key) for key in FACT_FIELDS}
        assumptions = {key: row_data.get(key) for key in ASSUMPTION_FIELDS}
        result = evaluate_candidate(facts, assumptions, source_verified=_is_checked(row_data.get("source_verified")))
        result["csv_row_number"] = int(index) + 2
        results.append(result)
    return {
        "valid_upload": True,
        "errors": [],
        "results": results,
        "rows_total": len(results),
        "rows_valid": sum(1 for r in results if r.get("valid")),
        "rows_invalid": sum(1 for r in results if not r.get("valid")),
    }
