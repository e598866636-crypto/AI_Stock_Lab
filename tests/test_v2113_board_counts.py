# -*- coding: utf-8 -*-
"""v2.11.4 全榜符合/顯示計數：截斷前總數不可遺失。"""
import pathlib

import pandas as pd

from engines.candlestick_board import build_candlestick_boards
from engines.market_boards import margin_boards, sbl_boards
from engines.ui_ranking_workspace import board_count_label, LOGIC_VERSION

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _series(ticker):
    rows = [{"ticker": ticker,
             "date": f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}",
             "open": 100.0, "high": 101.0, "low": 99.0,
             "close": 100.0, "volume": 1000.0} for i in range(120)]
    rows.append({"ticker": ticker, "date": "2026-12-29", "open": 102.0,
                 "high": 102.5, "low": 99.8, "close": 100.0,
                 "volume": 1000.0})
    rows.append({"ticker": ticker, "date": "2026-12-30", "open": 99.5,
                 "high": 103.5, "low": 99.2, "close": 103.0,
                 "volume": 3000.0})
    return rows


def test_candlestick_counts_before_truncation():
    rows = []
    for i in range(25):
        rows += _series(f"{1000 + i}")
    out = build_candlestick_boards(pd.DataFrame(rows), top_n=20)
    assert len(out["boards"]["bullish_engulfing"]) == 20
    assert out["counts"]["bullish_engulfing"] == 25
    assert out["counts"]["doji"] == 0
    empty = build_candlestick_boards(pd.DataFrame())
    assert empty["counts"]["bullish_engulfing"] == 0


def test_official_board_counts():
    sbl = sbl_boards([{"code": f"{i:04d}", "net_lots": i + 1,
                       "date": "2026-12-29"} for i in range(30)], top_n=20)
    assert len(sbl["shorting"]) == 20 and sbl["counts"]["shorting"] == 30
    margin = margin_boards(
        [{"code": f"{i:04d}", "margin_change_lots": i + 1,
          "short_change_lots": 0, "margin_balance_lots": 0,
          "short_margin_ratio_pct": 0, "date": "2026-12-29"}
         for i in range(25)], top_n=20)
    assert margin["counts"]["margin_increase"] == 25
    assert len(margin["margin_increase"]) == 20


def test_label_and_wiring():
    assert board_count_label("多頭吞噬", 25, 20) == \
        "多頭吞噬（符合 25 檔・顯示前 20 檔）"
    assert board_count_label("十字星", 3, 3) == "十字星（符合 3 檔・全數顯示）"
    assert LOGIC_VERSION == 121
    ui = (ROOT / "engines/ui_ranking_workspace.py").read_text(encoding="utf-8")
    assert ui.count("render_board_tabs(st, _") == 10
    assert "下載本榜顯示列" in ui
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.12.1"' in app
    assert "min_logic_version=121)" in app
