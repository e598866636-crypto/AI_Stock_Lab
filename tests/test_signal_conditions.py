import numpy as np
import pandas as pd
from engines.signal_conditions import CONDITIONS, evaluate_conditions, latest_status


def _df(n=30):
    close = np.linspace(100, 130, n)
    return pd.DataFrame({"date": pd.bdate_range("2026-01-01", periods=n),
                         "close": close, "sma_20": close - 5, "sma_60": close - 10,
                         "sma_120": close - 15, "rvol": [2.0] * n})


def test_and_logic_and_status():
    out = evaluate_conditions(_df(), ["站上月線", "站上季線", "量能放大"])
    assert out["全部成立"].all()
    assert latest_status(_df())["均線多頭排列"] is True
    assert len(CONDITIONS) >= 12
