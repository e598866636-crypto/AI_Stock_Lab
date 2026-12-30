"""v2.12.6 多週期動能一致性・趨勢效率榜測試。"""
import pathlib
import pandas as pd
from engines.multi_horizon_momentum_board import build_multi_horizon_boards, LOGIC_VERSION
ROOT = pathlib.Path(__file__).resolve().parents[1]

def _prices():
    rows = []
    # 1111: 穩定上升（每日+0.3%）四週期皆正、ER20=1
    c = 100.0
    for i in range(180):
        rows.append({"ticker": "1111", "date": f"2026-{(i//28)+1:02d}-{(i%28)+1:02d}",
                     "close": c, "volume": 1000}); c *= 1.003
    # 2222: 長期下跌後近5日反彈（短強長弱）
    closes = [200.0 - 0.5 * i for i in range(175)] + [112.5, 114, 116, 118, 120]
    for i, cc in enumerate(closes):
        rows.append({"ticker": "2222", "date": f"2026-{(i//28)+1:02d}-{(i%28)+1:02d}",
                     "close": cc, "volume": 1000})
    # 3333: 異常單日跳跌>11%
    for i, cc in enumerate([100.0] * 179 + [50.0]):
        rows.append({"ticker": "3333", "date": f"2026-{(i//28)+1:02d}-{(i%28)+1:02d}",
                     "close": cc, "volume": 1000})
    return pd.DataFrame(rows)

def test_boards_and_anomaly_exclusion():
    r = build_multi_horizon_boards(_prices(), names={"1111": "甲"})
    assert r["eligible"] == 3 and r["computable"] == 2
    assert r["excluded_anomaly_unadjusted"] == 1 and r["anomaly_tickers"] == ["3333"]
    assert r["eligible"] == r["computable"] + r["excluded_anomaly_unadjusted"] + r["excluded_invalid_price"]
    up = r["boards"]["all_horizon_up"]
    assert r["counts"]["all_horizon_up"] == 1 and up.iloc[0]["代號"] == "1111"
    assert up.iloc[0]["趨勢效率比ER20"] > 0.99
    assert r["counts"]["trend_efficiency"] == 1
    sw = r["boards"]["short_strong_long_weak"]
    assert r["counts"]["short_strong_long_weak"] == 1 and sw.iloc[0]["代號"] == "2222"
    assert sw.iloc[0]["近5日報酬%"] > 3 and sw.iloc[0]["近60日報酬%"] < 0

def test_empty_and_wiring():
    r = build_multi_horizon_boards(pd.DataFrame())
    assert r["eligible"] == 0 and all(v == 0 for v in r["counts"].values())
    assert LOGIC_VERSION == 126
    ui = (ROOT / "engines/ui_ranking_workspace.py").read_text(encoding="utf-8")
    assert "multi_horizon_momentum_board" in ui and "LOGIC_VERSION = 126" in ui
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.12.6"' in app and "min_logic_version=126" in app
    assert "v2.12.6" in (ROOT / "VERSION.txt").read_text(encoding="utf-8")
