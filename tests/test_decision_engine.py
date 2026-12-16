import pandas as pd

from engines.decision_engine import DecisionEngine


def test_missing_dimensions_are_not_counted_as_neutral_and_block_buy_ready():
    result = DecisionEngine.build_consensus(
        pd.Series({"market_regime": "", "stage_label": ""}),
        risk_level="🟢低風險", liquidity_level="🟢正常",
    )
    assert result["total_dims"] == 0
    assert result["potential_dims"] == 10
    assert result["data_coverage_pct"] == 0
    assert len(result["unavailable_dims"]) == 10
    assert result["neutral_count"] == 0
    assert result["decision"].startswith("🟡 WATCH")


def test_low_directional_coverage_cannot_produce_buy_ready():
    # 五個方向維度有效，其餘五個缺失：即使有效訊號全部偏多，也不得越過覆蓋率閘門。
    result = DecisionEngine.build_consensus(
        pd.Series({"market_regime": "大盤多頭", "stage_label": "Stage 2"}),
        rs_rating=90,
        canslim_report={"pct": 80},
        breakout_report={"grade": "A"},
        chip_report=None,
        risk_level="🟢低風險", liquidity_level="🟢正常",
    )
    assert result["bullish_count"] == 5
    assert result["total_dims"] == 5
    assert result["data_coverage_pct"] == 50.0
    assert result["decision"].startswith("🟡 WATCH")


def test_full_coverage_and_confirmed_veto_is_reported_explicitly():
    result = DecisionEngine.build_consensus(
        pd.Series({"market_regime": "大盤多頭", "stage_label": "Stage 2"}),
        rs_rating=90,
        canslim_report={"pct": 80},
        breakout_report={"grade": "A"},
        chip_report={"status": "ok", "institutional": {"total_net": 1}},
        sector_signal={"status": "ok", "signal": "疑似資金輪入"},
        risk_level="🔴高風險", liquidity_level="🟢正常",
        insider_report={"status": "ok", "max_pledge_pct": 5},
        news_report={"status": "ok", "summary_stats": {"weighted_bias_score": 2, "avg_event_confidence": 0.8}},
        chip_flow_report={"total": {"direction": "buy", "days": 3}},
    )
    assert result["data_coverage_pct"] == 100.0
    assert result["risk_veto"] is True
    assert result["decision"].startswith("🔴 NO TRADE")


def test_missing_risk_or_liquidity_prevents_trade_ready_status():
    result = DecisionEngine.build_consensus(
        pd.Series({"market_regime": "大盤多頭", "stage_label": "Stage 2"}),
        rs_rating=90, canslim_report={"pct": 80}, breakout_report={"grade": "A"},
        chip_report={"status": "ok", "institutional": {"total_net": 1}},
        sector_signal={"status": "ok", "signal": "輪入"},
        risk_level=None, liquidity_level="🟢正常",
        insider_report={"status": "ok", "max_pledge_pct": 5},
        news_report={"status": "ok", "summary_stats": {"weighted_bias_score": 2}},
        chip_flow_report={"total": {"direction": "buy", "days": 3}},
    )
    assert result["critical_data_missing"] is True
    assert result["decision"].startswith("🟡 WATCH")


def _all_bullish_inputs(market_date="2026-10-14", intraday=False):
    return dict(
        latest=pd.Series({"market_regime": "大盤多頭", "stage_label": "Stage 2", "date": market_date}),
        rs_rating=92,
        canslim_report={"pct": 85},
        breakout_report={"grade": "S"},
        chip_report={"status": "ok", "institutional": {"total_net": 100}},
        sector_signal={"status": "ok", "signal": "疑似資金輪入"},
        risk_level="🟢低風險", liquidity_level="🟢正常",
        insider_report={"status": "ok", "max_pledge_pct": 5},
        news_report={"status": "ok", "summary_stats": {"weighted_bias_score": 2}},
        chip_flow_report={"total": {"direction": "buy", "days": 5}},
        market_data_date=market_date,
        market_data_is_intraday_estimate=intraday,
        as_of_date="2026-10-14",
    )


def test_fresh_market_data_allows_rule_consensus_to_reach_buy_ready():
    result = DecisionEngine.build_consensus(**_all_bullish_inputs())
    assert result["market_data_freshness"] == "fresh"
    assert result["market_data_trade_gate"] is True
    assert result["decision"].startswith("🟢 BUY READY")


def test_stale_market_data_blocks_buy_ready():
    result = DecisionEngine.build_consensus(**_all_bullish_inputs(market_date="2026-09-01"))
    assert result["market_data_freshness"] == "stale"
    assert result["market_data_trade_gate"] is False
    assert result["decision"].startswith("🟡 WATCH")
    assert "行情新鮮度閘門" in result["decision"]


def test_intraday_estimate_blocks_final_trade_ready_status():
    result = DecisionEngine.build_consensus(**_all_bullish_inputs(intraday=True))
    assert result["market_data_freshness"] == "intraday_estimate"
    assert result["market_data_trade_gate"] is False
    assert result["decision"].startswith("🟡 WATCH")


def test_missing_or_future_market_date_blocks_buy_ready():
    missing = _all_bullish_inputs()
    missing["market_data_date"] = None
    missing["latest"] = pd.Series({"market_regime": "大盤多頭", "stage_label": "Stage 2"})
    result_missing = DecisionEngine.build_consensus(**missing)
    assert result_missing["market_data_freshness"] == "unknown"
    assert result_missing["decision"].startswith("🟡 WATCH")

    result_future = DecisionEngine.build_consensus(**_all_bullish_inputs(market_date="2026-10-15"))
    assert result_future["market_data_freshness"] == "future_dated"
    assert result_future["decision"].startswith("🟡 WATCH")


def test_structured_decision_reasons_and_failed_gates_explain_stale_data():
    result = DecisionEngine.build_consensus(**_all_bullish_inputs(market_date="2026-09-01"))
    assert result["failed_gates"]
    assert any(g["code"] == "market_data_not_tradeable" for g in result["failed_gates"])
    assert any("行情時間閘門未通過" in reason for reason in result["decision_reasons"])


def test_structured_reasons_disclose_missing_directional_dimensions():
    result = DecisionEngine.build_consensus(
        pd.Series({"market_regime": "大盤多頭", "stage_label": "Stage 2", "date": "2026-10-14"}),
        risk_level="🟢低風險", liquidity_level="🟢正常", as_of_date="2026-10-14",
    )
    assert any("資料不足" in reason for reason in result["decision_reasons"])
    assert any(g["code"] == "directional_coverage_low" for g in result["failed_gates"])
