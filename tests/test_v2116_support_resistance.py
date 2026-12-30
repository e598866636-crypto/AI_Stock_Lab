# -*- coding: utf-8 -*-
"""v2.12.0 支撐壓力距離・52週位置榜測試。"""
import pathlib

import pandas as pd

from engines.support_resistance_board import (
    build_support_resistance_boards, LOGIC_VERSION)

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _series(ticker, closes):
    return [{"ticker": ticker,
             "date": f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}",
             "close": float(c), "volume": 1000.0}
            for i, c in enumerate(closes)]


def test_near_resistance_support_and_position():
    rows = []
    # 壓力102（近120最高）、收盤101 距壓力約0.99%；52週高位
    rows += _series("1111", [90.0] * 118 + [95.0, 100.0, 102.0] + [100.0] * 9 + [101.0])
    # 支撐90、收盤91 距支撐約1.11%；52週低位
    rows += _series("2222", [110.0] * 118 + [105.0, 98.0, 90.0] + [95.0] * 5 + [100.0] * 4 + [91.0])
    # 已突破壓力：收盤105>壓力102，距壓力為負不入逼近榜
    rows += _series("3333", [90.0] * 118 + [95.0, 100.0, 102.0] + [100.0] * 9 + [105.0])
    out = build_support_resistance_boards(pd.DataFrame(rows),
                                          names={"1111": "甲"})
    assert out["eligible"] == 3 and out["excluded_nonrep"] == 0
    assert out["eligible"] == out["computable"] + out["excluded_invalid_price"] + out["excluded_anomaly_unadjusted"]
    b = out["boards"]
    assert "1111" in list(b["near_resistance"]["代號"])
    assert "3333" not in list(b["near_resistance"]["代號"])
    assert "2222" in list(b["near_support"]["代號"])
    assert "1111" in list(b["high_52w_position"]["代號"])
    assert "2222" in list(b["low_52w_position"]["代號"])
    assert out["counts"]["near_resistance"] == len(b["near_resistance"])
    row = b["near_resistance"].set_index("代號").loc["1111"]
    assert row["名稱"] == "甲" and row["視窗根數"] == 131


def test_nonrep_and_empty():
    rows = _series("1111", [100.0] * 130)
    rows += _series("9999", [100.0] * 125)  # 最新日較舊
    out = build_support_resistance_boards(pd.DataFrame(rows))
    assert out["excluded_nonrep"] == 1 and out["eligible"] == 1
    assert build_support_resistance_boards(pd.DataFrame())["eligible"] == 0


def test_version_and_wiring():
    assert LOGIC_VERSION == 122
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.12.2"' in app
    assert "min_logic_version=122)" in app
    ui = (ROOT / "engines/ui_ranking_workspace.py").read_text(encoding="utf-8")
    assert "support_resistance_board" in ui
    assert "支撐壓力距離" in ui
    assert "v2.12.2" in (ROOT / "VERSION.txt").read_text(encoding="utf-8")
