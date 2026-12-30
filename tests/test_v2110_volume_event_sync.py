# -*- coding: utf-8 -*-
"""v2.11.4：爆量長紅長黑・連續量增榜＋同步狀態一致性。"""
import pathlib

import pandas as pd

from engines.volume_event_board import build_volume_event_boards

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _frame(ticker, last):
    rows = []
    for i in range(130):
        rows.append({"ticker": ticker, "date": f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}",
                     "open": 100.0, "high": 101.0, "low": 99.0,
                     "close": 100.0, "volume": 1000.0})
    rows[-1].update(last)
    return rows


def test_volume_long_red_and_black():
    rows = _frame("1111", {"open": 100.0, "high": 106.0, "low": 99.5,
                           "close": 105.0, "volume": 3000.0})
    rows += _frame("2222", {"open": 100.0, "high": 100.5, "low": 94.0,
                            "close": 95.0, "volume": 3000.0})
    out = build_volume_event_boards(pd.DataFrame(rows), names={"1111": "甲"})
    assert out["eligible"] == 2
    assert list(out["boards"]["volume_long_red"]["代號"]) == ["1111"]
    assert list(out["boards"]["volume_long_black"]["代號"]) == ["2222"]


def test_rising_volume_up():
    rows = _frame("3333", {"open": 100.0, "high": 102.0, "low": 99.5,
                           "close": 101.0, "volume": 1500.0})
    rows[-2]["volume"] = 1300.0
    rows[-3]["volume"] = 1100.0
    rows[-2]["close"] = 100.5
    out = build_volume_event_boards(pd.DataFrame(rows))
    assert list(out["boards"]["rising_volume_up"]["代號"]) == ["3333"]


def test_empty_universe():
    out = build_volume_event_boards(pd.DataFrame())
    assert out["eligible"] == 0
    assert all(b.empty for b in out["boards"].values())


def test_version_and_guards():
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    ui = (ROOT / "engines/ui_ranking_workspace.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.12.4"' in app
    assert "min_logic_version=124" in app
    assert "LOGIC_VERSION = 124" in ui
    assert "volume_event_board" in ui
    assert "TQAI Pro Enterprise v2.12.4" in (ROOT / "VERSION.txt").read_text(encoding="utf-8")
    assert "v2.12.4" in (ROOT / "README.md").read_text(encoding="utf-8")
    assert "v2.12.4" in (ROOT / "替換說明.md").read_text(encoding="utf-8")
    sync = (ROOT / "engines/auto_data_sync_engine.py").read_text(encoding="utf-8")
    assert "status_reason" in sync and "warnings" in sync
