# -*- coding: utf-8 -*-
import math
import pandas as pd
from engines.volatility_board import build_volatility_boards, LOGIC_VERSION


def _series(ticker, closes, vols=None):
    n = len(closes)
    vols = vols or [1000000] * n
    return pd.DataFrame({
        "ticker": [ticker] * n,
        "date": pd.date_range("2025-01-01", periods=n).strftime("%Y-%m-%d"),
        "open": closes, "high": [c * 1.01 for c in closes],
        "low": [c * 0.99 for c in closes], "close": closes,
        "volume": vols})


def test_logic_and_wiring():
    assert LOGIC_VERSION == 125
    src = open("engines/ui_ranking_workspace.py", encoding="utf-8").read()
    assert "volatility_board" in src and "波動狀態" in src
    assert "2.12.5" in open("VERSION.txt", encoding="utf-8").read()


def test_boards_reconcile():
    # 平穩上升：低波動；劇烈震盪：高ATR
    calm = [100 * (1.001 ** i) for i in range(300)]
    wild = [100 * (1 + 0.08 * math.sin(i)) for i in range(300)]
    prices = pd.concat([_series("1111", calm), _series("2222", wild)],
                       ignore_index=True)
    r = build_volatility_boards(prices, names={"1111": "平穩", "2222": "震盪"})
    assert r["eligible"] == r["computable"] + r["excluded_invalid_price"] \
        + r["excluded_anomaly_unadjusted"]
    assert set(r["boards"]) == {"vol_squeeze", "vol_expansion",
                                "high_atr", "vol_calm_uptrend"}
    for k, df in r["boards"].items():
        assert r["counts"][k] >= len(df)
    high = r["boards"]["high_atr"]
    if len(high):
        assert (high["ATR14%"] >= 5).all()
