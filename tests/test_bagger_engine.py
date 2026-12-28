from research.bagger_engine import evaluate_candidate
from research.bagger_registry import list_candidates, save_candidate, delete_candidate


def good_facts(**overrides):
    facts = {
        "ticker": "TEST", "company_name": "示範成長公司",
        "market_cap_twd_mn": 50000, "revenue_twd_mn": 18000,
        "revenue_cagr_3y_pct": 22, "gross_margin_pct": 42,
        "operating_margin_pct": 16, "roic_pct": 14,
        "fcf_positive_years_3y": 2, "net_debt_to_ebitda": 0.7,
        "share_count_change_3y_pct": 4, "source_date": "2025 年報",
        "available_date": "2026-03-15", "as_of_date": "2026-10-14",
        "source_type": "公司年報／季報",
    }
    facts.update(overrides)
    return facts


def good_assumptions(**overrides):
    assumptions = {"base_revenue_cagr_pct": 20, "base_net_margin_pct": 12, "terminal_pe": 25, "horizon_years": 10, "forecast_share_count_change_3y_pct": 3}
    assumptions.update(overrides)
    return assumptions


def test_valid_candidate_has_transparent_scores_and_three_scenarios():
    result = evaluate_candidate(good_facts(), good_assumptions(), source_verified=True)
    assert result["valid"] is True
    assert 0 <= result["score"] <= 100
    assert result["coverage_pct"] == 100
    assert set(result["scenarios"]) == {"bear", "base", "bull"}
    assert "probability_pct" not in result
    assert "required_cagr" in result
    assert len(result["required_cagr"]) == 3
    hundred = next(r for r in result["required_cagr"] if r["target_multiple"] == 100)
    assert hundred["required_revenue_twd_mn"] > result["facts"]["revenue_twd_mn"]
    assert result["evidence_complete"] is True


def test_missing_critical_data_is_not_silently_zero_filled():
    facts = good_facts(share_count_change_3y_pct=None)
    result = evaluate_candidate(facts, good_assumptions(), source_verified=True)
    assert result["valid"] is False
    assert any("股數變化" in e for e in result["errors"])


def test_missing_optional_dimension_reduces_coverage_and_flags_evidence():
    result = evaluate_candidate(good_facts(roic_pct=None, net_debt_to_ebitda=None), good_assumptions(), source_verified=True)
    assert result["valid"] is True
    assert result["coverage_pct"] < 100
    assert result["evidence_complete"] is False
    assert result["missing_dimensions"]


def test_unverified_source_never_classifies_as_high_potential_research():
    result = evaluate_candidate(good_facts(), good_assumptions(), source_verified=False)
    assert result["valid"] is True
    assert result["evidence_complete"] is False
    assert result["classification"] == "證據不足／待核實"


def test_bear_base_bull_scenarios_ordering_under_positive_growth_assumptions():
    result = evaluate_candidate(good_facts(), good_assumptions(), source_verified=True)
    scenario = result["scenarios"]
    assert scenario["bear"]["per_share_multiple"] <= scenario["base"]["per_share_multiple"]
    assert scenario["base"]["per_share_multiple"] <= scenario["bull"]["per_share_multiple"]


def test_scenario_output_is_assumption_sensitive_not_probability():
    low = evaluate_candidate(good_facts(), good_assumptions(base_revenue_cagr_pct=5), source_verified=True)
    high = evaluate_candidate(good_facts(), good_assumptions(base_revenue_cagr_pct=35), source_verified=True)
    assert high["scenarios"]["base"]["per_share_multiple"] > low["scenarios"]["base"]["per_share_multiple"]
    assert "不是長期複利預測" in high["disclosure"]


def test_invalid_ranges_are_rejected():
    result = evaluate_candidate(good_facts(gross_margin_pct=180), good_assumptions(), source_verified=True)
    assert result["valid"] is False
    assert any("毛利率" in e for e in result["errors"])


def test_registry_save_list_delete_roundtrip(tmp_path):
    result = evaluate_candidate(good_facts(), good_assumptions(), source_verified=True)
    path = tmp_path / "watchlist.json"
    record = save_candidate(result, str(path))
    rows = list_candidates(str(path))
    assert len(rows) == 1
    assert rows[0]["case_id"] == record["case_id"]
    assert rows[0]["ticker"] == "TEST"
    assert delete_candidate(record["case_id"], str(path)) is True
    assert list_candidates(str(path)) == []


def test_registry_refuses_invalid_evaluation(tmp_path):
    bad = evaluate_candidate(good_facts(market_cap_twd_mn=0), good_assumptions(), source_verified=True)
    try:
        save_candidate(bad, str(tmp_path / "watchlist.json"))
    except ValueError:
        pass
    else:
        raise AssertionError("invalid research result should not be saved")


def test_rejects_information_published_after_research_as_of_date():
    facts = good_facts(available_date="2026-10-15", as_of_date="2026-10-14")
    result = evaluate_candidate(facts, good_assumptions(), source_verified=True)
    assert result["valid"] is False
    assert any("晚於研究基準日期" in e for e in result["errors"])


def test_unparseable_publication_date_is_rejected():
    result = evaluate_candidate(good_facts(available_date="2026/03/15"), good_assumptions(), source_verified=True)
    assert result["valid"] is False
    assert any("YYYY-MM-DD" in e for e in result["errors"])


def test_unverified_source_type_cannot_pass_evidence_gate_even_if_checkbox_true():
    result = evaluate_candidate(good_facts(source_type="自行估計／尚未核實"), good_assumptions(), source_verified=True)
    assert result["valid"] is True
    assert result["source_verified"] is False
    assert result["evidence_complete"] is False


def test_missing_forecast_share_count_assumption_is_rejected():
    result = evaluate_candidate(good_facts(), good_assumptions(forecast_share_count_change_3y_pct=None), source_verified=True)
    assert result["valid"] is False
    assert any("未來每三年股數變化" in e for e in result["errors"])


def test_blank_csv_metadata_is_treated_as_missing_not_literal_nan():
    facts = good_facts(source_date=float("nan"), available_date=float("nan"))
    result = evaluate_candidate(facts, good_assumptions(), source_verified=False)
    assert result["valid"] is True
    assert result["source_date"] is None
    assert result["available_date"] is None
    assert result["evidence_complete"] is False


def test_loss_making_bear_case_marks_pe_valuation_not_applicable():
    result = evaluate_candidate(good_facts(), good_assumptions(base_net_margin_pct=3), source_verified=True)
    assert result["valid"] is True
    assert result["scenarios"]["bear"]["valuation_applicable"] is False
    assert result["scenarios"]["bear"]["per_share_multiple"] is None
    assert any("P/E 法在該情境不適用" in item for item in result["warnings"])

def test_nonpositive_base_terminal_margin_is_rejected_for_pe_model():
    result = evaluate_candidate(good_facts(), good_assumptions(base_net_margin_pct=0), source_verified=True)
    assert result["valid"] is False
    assert any("終值淨利率必須大於 0%" in item for item in result["errors"])


def test_unreported_source_type_does_not_pass_evidence_gate():
    result = evaluate_candidate(good_facts(source_type="未註明"), good_assumptions(), source_verified=True)
    assert result["valid"] is True
    assert result["source_verified"] is False
    assert result["evidence_complete"] is False


def test_stale_financial_source_does_not_pass_evidence_gate():
    facts = good_facts(available_date="2024-01-01", as_of_date="2026-10-14")
    result = evaluate_candidate(facts, good_assumptions(), source_verified=True)
    assert result["valid"] is True
    assert result["source_age_days"] > 550
    assert result["evidence_complete"] is False
    assert any("新鮮度門檻" in warning for warning in result["warnings"])
