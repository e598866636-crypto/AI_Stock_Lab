import pandas as pd
from engines.trend_signals import classify_strength, compute_trend_markers


def _df(scores):
    return pd.DataFrame({
        "date": pd.date_range("2026-01-01", periods=len(scores)),
        "close": [100.0] * len(scores),
        "sma_60": [90.0] * len(scores),
        "trend_score": scores,
    })


def test_buy_marker_on_cross_up():
    out = compute_trend_markers(_df([60, 65, 72, 75]))
    assert list(out["marker"]) == ["", "", "B", ""]


def test_sell_marker_on_cross_down():
    out = compute_trend_markers(_df([60, 50, 44, 40]))
    assert list(out["marker"]) == ["", "", "S", ""]


def test_classify():
    assert classify_strength(_df([80])) == "強勢"
    assert classify_strength(_df([30])) == "弱勢"
    assert classify_strength(_df([55])) == "中性"
