"""v2.9.61：ui_format_helpers 與 trend_score OOS 純邏輯測試。"""
import math

import pandas as pd

from engines.ui_format_helpers import (
    EXPERIMENTAL_SCORE_WARNING,
    format_metric_value,
    format_stars,
    trend_state_label,
)
from research.trend_score_oos import evaluate_oos, ic_summary, verdict


def test_format_metric_value_matches_legacy_fmt():
    assert format_metric_value(1.234, decimals=2) == "1.23"
    assert format_metric_value(0.123, suffix="%", multiplier=100) == "12.3%"
    assert format_metric_value(float("nan")) == "資料不足"
    assert format_metric_value(None) == "資料不足"


def test_format_stars_clamps():
    assert format_stars(3) == "★★★☆☆"
    assert format_stars(9) == "★★★★★"
    assert format_stars(-1) == "☆☆☆☆☆"
    assert format_stars("x") == "☆☆☆☆☆"


def test_trend_state_label_thresholds():
    assert "強勢" in trend_state_label(70)
    assert "中性" in trend_state_label(45)
    assert "弱勢" in trend_state_label(44.9)
    assert trend_state_label(float("nan")) == "資料不足"


def test_experimental_warning_names_all_scores():
    for name in ("ai_score", "momentum", "Breakout", "CAN SLIM", "五維"):
        assert name in EXPERIMENTAL_SCORE_WARNING


def _panel():
    rows = []
    dates = pd.bdate_range("2026-12-01", periods=40)
    for d in dates:
        for i in range(10):
            rows.append({
                "date": d, "ticker": f"{1000 + i}",
                "trend_score": i * 10.0, "ai_score": 50.0,
                "fwd5": i * 0.001, "fwd20": i * 0.002,
            })
    return pd.DataFrame(rows)


def test_oos_perfect_rank_ic_and_cutoff():
    result = evaluate_oos(_panel(), cutoff="2026-12-17")
    trend = result["factors"]["trend_score"]["h20"]
    assert abs(trend["ic_overlap"] - 1.0) < 1e-9
    assert abs(trend["ic_nonoverlap"] - 1.0) < 1e-9
    assert result["oos_date_min"] >= "2026-12-17"
    assert result["panel_tickers"] == 10


def test_ic_summary_insufficient_data():
    empty = pd.DataFrame(columns=["date", "trend_score", "fwd5"])
    s = ic_summary(empty, "trend_score", 5)
    assert s["n_days"] == 0 and math.isnan(s["ic_overlap"])


def test_verdict_insufficient_sample():
    result = {"factors": {"trend_score": {"h20": {
        "n_days_nonoverlap": 1, "ic_nonoverlap": 0.2}}}}
    assert "樣本不足" in verdict(result)
