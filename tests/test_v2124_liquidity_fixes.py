import pathlib
import pandas as pd
from engines.liquidity_board import build_liquidity_boards, LOGIC_VERSION
ROOT = pathlib.Path(__file__).resolve().parents[1]

def _series(tk, price, vol_fn, drift=0.02):
    rows = []
    p = price
    for i in range(130):
        p *= (1 + drift if i % 2 == 0 else 1 - drift / 2)
        rows.append({"ticker": tk, "date": f"2026-{(i//28)+1:02d}-{(i%28)+1:02d}",
                     "close": p, "volume": vol_fn(i)})
    return rows

def test_threshold_discriminates_and_zero_volume_disclosed():
    # 3333: amt ~10*50000/1e8=0.005億, Amihud huge -> in board
    # 4444: amt ~10*5_000_000/1e8=0.5億 boundary, Amihud ~0.03 -> not in
    rows = _series("3333", 10.0, lambda i: 0 if i >= 125 else 50_000)
    rows += _series("4444", 10.0, lambda i: 5_000_000)
    r = build_liquidity_boards(pd.DataFrame(rows))
    assert LOGIC_VERSION == 126
    low = r["boards"]["low_liquidity_amihud"]
    assert list(low["代號"]) == ["3333"]
    row = low.iloc[0]
    assert row["近20日零量天數"] == 5
    assert row["Amihud計算天數(排除零量日)"] == 15
    assert "Amihud非流動性20(每億元)" in low.columns

def test_improving_base_floor():
    # 5555 tiny base: prev amt ~0.001億, recent 0.6億 multiple huge -> excluded by base floor
    rows = _series("5555", 10.0, lambda i: 6_000_000 if i >= 110 else 10_000, drift=0.001)
    # 6666 base 0.2億 -> recent 0.6億 multiple 3 -> included
    rows += _series("6666", 10.0, lambda i: 6_000_000 if i >= 110 else 2_000_000, drift=0.001)
    r = build_liquidity_boards(pd.DataFrame(rows))
    imp = r["boards"]["liquidity_improving"]
    assert list(imp["代號"]) == ["6666"]

def test_wiring_labels():
    ui = (ROOT / "engines/ui_ranking_workspace.py").read_text(encoding="utf-8")
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert "低流動性高衝擊（Amihud≥0.20/億元" in ui
    assert "零量日不進Amihud分母" in ui and "前40日=近20日之前40個交易日" in ui
    assert "LOGIC_VERSION = 126" in ui
    assert 'APP_VERSION = "v2.12.6"' in app and "min_logic_version=126" in app
