# -*- coding: utf-8 -*-
"""v2.10.3 型態掃描：波動收縮/口袋樞紐/量縮回檔/樞紐突破。"""
from pathlib import Path

import pandas as pd

from engines.setup_scanner import LOGIC_VERSION, build_setup_boards

ROOT = Path(__file__).resolve().parent.parent


def _series(ticker, closes, vols=None, spread=0.02, start="2025-01-01"):
    dates = pd.bdate_range(start, periods=len(closes)).strftime("%Y-%m-%d")
    vols = vols or [1000] * len(closes)
    return pd.DataFrame({
        "ticker": ticker, "date": dates,
        "open": closes, "close": closes,
        "high": [c * (1 + spread) for c in closes],
        "low": [c * (1 - spread) for c in closes],
        "volume": vols})


def test_logic_and_version():
    assert LOGIC_VERSION == 103
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.10.6"' in app
    assert "min_logic_version=106" in app


def test_pocket_pivot_and_breakout():
    closes = [100 + i * 0.1 for i in range(130)]
    vols = [1000] * 130
    closes[-2] = closes[-3] - 1      # 前一日下跌、量 1000
    closes[-1] = closes[-3] + 5      # 今日上漲突破
    vols[-1] = 3000                  # 量 > 下跌最大量且相對量>=1.5
    out = build_setup_boards(_series("2330", closes, vols),
                             names={"2330": "台積電"})
    assert out["eligible"] == 1
    pp = out["boards"]["pocket_pivot"]
    assert list(pp["代號"]) == ["2330"] and pp.iloc[0]["名稱"] == "台積電"
    assert list(out["boards"]["pivot_breakout"]["代號"]) == ["2330"]


def test_volatility_contraction_and_quiet_pullback():
    closes = [50 + i * 0.2 for i in range(120)] + [74.0] * 10
    vols = [2000] * 120 + [800] * 10
    df = _series("1234", closes, vols, spread=0.03)
    df.loc[df.index[-10:], "high"] = df["close"].iloc[-10:] * 1.005
    df.loc[df.index[-10:], "low"] = df["close"].iloc[-10:] * 0.995
    out = build_setup_boards(df)
    assert "1234" in list(out["boards"]["volatility_contraction"]["代號"])
    assert "1234" in list(out["boards"]["quiet_pullback"]["代號"])


def test_stale_excluded_and_empty():
    a = _series("1111", [10.0] * 130)
    b = _series("2222", [10.0] * 130, start="2024-01-01")
    out = build_setup_boards(pd.concat([a, b]))
    assert out["eligible"] == 1 and out["excluded_stale"] == 1
    assert build_setup_boards(None)["eligible"] == 0
    assert build_setup_boards(pd.DataFrame())["as_of"] is None
