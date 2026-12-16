import pandas as pd
from research.bagger_batch import evaluate_batch_frame, TEMPLATE_COLUMNS


def row(**overrides):
    record = {
        "ticker": "TEST", "company_name": "示範公司", "market_cap_twd_mn": 50000,
        "revenue_twd_mn": 18000, "revenue_cagr_3y_pct": 22, "gross_margin_pct": 42,
        "operating_margin_pct": 16, "roic_pct": 14, "fcf_positive_years_3y": 2,
        "net_debt_to_ebitda": 0.7, "share_count_change_3y_pct": 4,
        "source_date": "2025 年報", "available_date": "2026-03-15", "as_of_date": "2026-10-14",
        "source_type": "公司年報／季報", "source_verified": "true", "base_revenue_cagr_pct": 20,
        "base_net_margin_pct": 12, "terminal_pe": 25, "forecast_share_count_change_3y_pct": 3,
        "horizon_years": 10,
    }
    record.update(overrides)
    return record


def test_batch_evaluates_each_row_without_persisting():
    frame = pd.DataFrame([row(), row(ticker="TEST2", company_name="第二家公司")])
    result = evaluate_batch_frame(frame)
    assert result["valid_upload"] is True
    assert result["rows_total"] == 2
    assert result["rows_valid"] == 2
    assert len(result["results"]) == 2
    assert result["results"][1]["ticker"] == "TEST2"


def test_batch_reports_missing_required_columns():
    result = evaluate_batch_frame(pd.DataFrame([{"ticker": "TEST"}]))
    assert result["valid_upload"] is False
    assert "CSV 缺少必要欄位" in result["errors"][0]


def test_batch_allows_missing_optional_facts_but_marks_evidence_weak():
    data = row(roic_pct=None, net_debt_to_ebitda=None, gross_margin_pct=None, operating_margin_pct=None, source_verified="false")
    result = evaluate_batch_frame(pd.DataFrame([data]))
    assert result["valid_upload"] is True
    candidate = result["results"][0]
    assert candidate["valid"] is True
    assert candidate["evidence_complete"] is False
    assert candidate["coverage_pct"] < 85


def test_batch_future_published_data_is_rejected_at_row_level():
    result = evaluate_batch_frame(pd.DataFrame([row(available_date="2026-10-15")]))
    assert result["valid_upload"] is True
    candidate = result["results"][0]
    assert candidate["valid"] is False
    assert any("晚於研究基準日期" in e for e in candidate["errors"])


def test_batch_empty_and_oversized_files_are_rejected():
    empty = evaluate_batch_frame(pd.DataFrame(columns=TEMPLATE_COLUMNS))
    assert empty["valid_upload"] is False
    oversized = evaluate_batch_frame(pd.DataFrame([row()] * 3), max_rows=2)
    assert oversized["valid_upload"] is False
    assert "最多處理" in oversized["errors"][0]
