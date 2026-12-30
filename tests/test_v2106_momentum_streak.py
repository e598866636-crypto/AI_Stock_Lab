"""v2.11.0：連漲連跌・乖離極端・量價背離榜。"""
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def _prices(ticker, closes, vols=None, end="2026-12-29"):
    dates = pd.bdate_range(end=end, periods=len(closes))
    vols = vols or [1000] * len(closes)
    return pd.DataFrame({
        "ticker": ticker, "date": [d.strftime("%Y-%m-%d") for d in dates],
        "open": closes, "high": [c * 1.01 for c in closes],
        "low": [c * 0.99 for c in closes], "close": closes,
        "volume": vols})


def test_up_and_down_streak_boards():
    from engines.momentum_streak_board import build_momentum_streak_boards
    up = [100.0] * 120 + [101, 102, 103, 104, 105]
    down = [100.0] * 120 + [99, 98, 97, 96]
    flat = [100.0] * 125
    # 對齊最新日：down 補一根平盤會中斷，改用同長度
    down = [100.0] * 121 + [99, 98, 97, 96]
    df = pd.concat([_prices("1111", up), _prices("2222", down),
                    _prices("3333", flat)], ignore_index=True)
    r = build_momentum_streak_boards(df, names={"1111": "甲"})
    assert r["as_of"] == "2026-12-29" and r["eligible"] == 3
    upb = r["boards"]["up_streak"]
    assert list(upb["代號"]) == ["1111"]
    assert upb.iloc[0]["連續天數"] == 5
    assert upb.iloc[0]["名稱"] == "甲"
    downb = r["boards"]["down_streak"]
    assert list(downb["代號"]) == ["2222"]
    assert downb.iloc[0]["連續累計%"] < 0


def test_deviation_and_divergence():
    from engines.momentum_streak_board import build_momentum_streak_boards
    # 長期 100 後急漲至 130：乖離 MA60 大；最後一根新高量縮
    closes = [100.0] * 120 + [110, 115, 120, 125, 130]
    vols = [1000] * 124 + [500]
    df = _prices("4444", closes, vols)
    r = build_momentum_streak_boards(df)
    dev = r["boards"]["deviation_extreme"]
    assert list(dev["代號"]) == ["4444"]
    assert dev.iloc[0]["乖離MA60%"] >= 15
    div = r["boards"]["price_volume_divergence"]
    assert list(div["代號"]) == ["4444"]
    assert div.iloc[0]["背離型態"] == "20日新高量縮"


def test_nonrep_excluded_and_empty():
    from engines.momentum_streak_board import build_momentum_streak_boards
    a = _prices("1111", [100.0] * 125)
    b = _prices("2222", [100.0] * 125, end="2026-12-24")
    c = _prices("3333", [100.0] * 125)
    r = build_momentum_streak_boards(pd.concat([a, b, c], ignore_index=True))
    assert r["excluded_nonrep"] == 1 and r["eligible"] == 2
    assert build_momentum_streak_boards(None)["eligible"] == 0
    assert build_momentum_streak_boards(pd.DataFrame())["as_of"] is None


def test_version_and_ui_wiring():
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.12.6"' in app
    assert "min_logic_version=126" in app
    ui = (ROOT / "engines/ui_ranking_workspace.py").read_text(encoding="utf-8")
    assert "LOGIC_VERSION = 126" in ui
    assert "momentum_streak_board" in ui and "連漲連跌" in ui
    eng = (ROOT / "engines/momentum_streak_board.py").read_text(encoding="utf-8")
    assert "LOGIC_VERSION = 126" in eng
