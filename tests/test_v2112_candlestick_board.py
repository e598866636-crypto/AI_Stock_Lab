# -*- coding: utf-8 -*-
"""v2.11.4 K線型態榜測試。"""
import pathlib

import pandas as pd

from engines.candlestick_board import build_candlestick_boards, LOGIC_VERSION

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _series(ticker, last2):
    rows = []
    for i in range(120):
        rows.append({"ticker": ticker, "date": f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}",
                     "open": 100.0, "high": 101.0, "low": 99.0,
                     "close": 100.0, "volume": 1000.0})
    for j, (o, h, lo, c, v) in enumerate(last2):
        rows.append({"ticker": ticker, "date": f"2026-12-{29 + j:02d}",
                     "open": o, "high": h, "low": lo, "close": c, "volume": v})
    return rows


def test_engulfing_and_shadows():
    rows = []
    # 多頭吞噬：昨黑 102->100，今紅 99.5->103
    rows += _series("1111", [(102, 102.5, 99.8, 100, 1000), (99.5, 103.5, 99.2, 103, 3000)])
    # 空頭吞噬：昨紅 100->102，今黑 102.5->99
    rows += _series("2222", [(100, 102.5, 99.8, 102, 1000), (102.5, 103, 98.8, 99, 3000)])
    # 長下影：開100 收100.5 高101 低95
    rows += _series("3333", [(100, 101, 99, 100, 1000), (100, 101, 95, 100.5, 2000)])
    # 長上影：開100 收99.5 高106 低99
    rows += _series("4444", [(100, 101, 99, 100, 1000), (100, 106, 99, 99.5, 2000)])
    # 十字星：開100 收100.05 高102 低98
    rows += _series("5555", [(100, 101, 99, 100, 1000), (100, 102, 98, 100.05, 2000)])
    out = build_candlestick_boards(pd.DataFrame(rows), names={"1111": "甲"})
    assert out["eligible"] == 5 and out["excluded_nonrep"] == 0
    b = out["boards"]
    assert list(b["bullish_engulfing"]["代號"]) == ["1111"]
    assert list(b["bearish_engulfing"]["代號"]) == ["2222"]
    assert "3333" in list(b["long_lower_shadow"]["代號"])
    assert "4444" in list(b["long_upper_shadow"]["代號"])
    assert "5555" in list(b["doji"]["代號"])
    assert "_bull" not in b["bullish_engulfing"].columns


def test_nonrep_excluded_and_empty():
    rows = _series("1111", [(102, 102.5, 99.8, 100, 1000), (99.5, 103.5, 99.2, 103, 3000)])
    rows += _series("9999", [(100, 101, 99, 100, 1000)])  # 最新日較舊
    out = build_candlestick_boards(pd.DataFrame(rows))
    assert out["excluded_nonrep"] == 1 and out["eligible"] == 1
    assert build_candlestick_boards(pd.DataFrame())["eligible"] == 0


def test_version_and_wiring():
    assert LOGIC_VERSION == 123
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.12.3"' in app
    assert "min_logic_version=123)" in app
    ui = (ROOT / "engines/ui_ranking_workspace.py").read_text(encoding="utf-8")
    assert "candlestick_board" in ui and "LOGIC_VERSION = 123" in ui
    assert "v2.12.3" in (ROOT / "VERSION.txt").read_text(encoding="utf-8")
