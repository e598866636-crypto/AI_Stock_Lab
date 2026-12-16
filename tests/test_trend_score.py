import numpy as np
import pandas as pd
from engines.trend_score import add_trend_score
from research.factor_ic import daily_rank_ic


def test_trend_score_bounds_and_direction():
    n = 120
    up = pd.DataFrame({"close": np.linspace(100, 160, n)})
    down = pd.DataFrame({"close": np.linspace(160, 100, n)})
    assert add_trend_score(up)["trend_score"].iloc[-1] > 70
    assert add_trend_score(down)["trend_score"].iloc[-1] < 30


def test_daily_rank_ic_perfect():
    panel = pd.DataFrame({
        "date": ["2026-01-01"] * 5 + ["2026-01-02"] * 5,
        "f": list(range(5)) * 2,
        "fwd5": [0.01 * i for i in range(5)] * 2,
    })
    assert abs(daily_rank_ic(panel, "f", 5) - 1.0) < 1e-9
