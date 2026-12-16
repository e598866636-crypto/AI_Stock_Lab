import numpy as np
import pandas as pd
from engines.kzone_chart import build_kzone_figure, MAX_PANELS, PANELS


def _df(n=80):
    close = 100 + np.cumsum(np.random.default_rng(1).normal(0, 1, n))
    return pd.DataFrame({
        "date": pd.bdate_range("2026-01-01", periods=n), "open": close,
        "high": close + 1, "low": close - 1, "close": close,
        "volume": [1000] * n, "sma_20": close, "sma_60": close,
        "macd_hist": [0.1] * n, "macd_dif": [0.2] * n, "macd_dea": [0.1] * n,
        "k_9": [50] * n, "d_9": [50] * n, "rsi_14": [50] * n,
        "ai_score": [60] * n, "trend_score": [55] * n, "obv": list(range(n)),
    })


def test_panels_and_cap():
    fig = build_kzone_figure(_df(), panels=PANELS + PANELS)
    assert fig.layout.hovermode == "x unified"
    assert len(fig.data) >= 1 + MAX_PANELS


def test_price_only():
    fig = build_kzone_figure(_df(), panels=[])
    assert fig.data[0].type == "candlestick"
