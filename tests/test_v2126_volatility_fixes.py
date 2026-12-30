# -*- coding: utf-8 -*-
import math
import pandas as pd
from engines.volatility_board import build_volatility_boards, LOGIC_VERSION
from engines.rs_line_board import build_rs_line_boards, _hv_percentile
import numpy as np


def _series(ticker, closes):
    n = len(closes)
    return pd.DataFrame({
        "ticker": [ticker] * n,
        "date": pd.date_range("2025-01-01", periods=n).strftime("%Y-%m-%d"),
        "open": closes, "high": [c * 1.01 for c in closes],
        "low": [c * 0.99 for c in closes], "close": closes,
        "volume": [1000000] * n})


def test_logic_title_and_atr_percentile_column():
    assert LOGIC_VERSION == 126
    src = open("engines/ui_ranking_workspace.py", encoding="utf-8").read()
    assert "波動狀態・HV百分位・ATR" in src
    assert "波動狀態・ATR百分位" not in src
    calm = [100 * (1.002 ** i) * (1 + (0.02 if i < 350 else 0.001) * math.sin(i)) for i in range(400)]
    r = build_volatility_boards(_series("1111", calm), names={"1111": "平穩"})
    df = r["boards"]["vol_calm_uptrend"]
    assert len(df) == 1
    row = df.iloc[0]
    assert "ATR14%百分位" in df.columns and 0 <= row["ATR14%百分位"] <= 100
    assert row["ATR視窗根數"] == 250
    assert row["HV視窗根數"] == 250  # 含今日恰250，非251
    assert "相對MA60%" in df.columns


def test_rs_hv_window_250_and_ma60_distance():
    close = np.array([100 * (1.002 ** i) * (1 + (0.02 if i < 350 else 0.001) * math.sin(i)) for i in range(400)], dtype=float)
    pct, n = _hv_percentile(close)
    assert n == 250 and pct is not None
    bench = _series("^TWII", [1000.0] * 400)
    stock = _series("1111", list(close))
    r = build_rs_line_boards(pd.concat([bench, stock], ignore_index=True),
                             names={"1111": "平穩"})
    df = r["boards"]["low_vol_percentile"]
    assert len(df) == 1
    assert "相對MA60%" in df.columns and df.iloc[0]["相對MA60%"] > 0
    assert df.iloc[0]["HV樣本"] == 250
