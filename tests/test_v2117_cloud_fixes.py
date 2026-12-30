# -*- coding: utf-8 -*-
"""v2.11.7：8084 未調整異常列排除、策略候選近漲停/流動性未驗證
fail-closed、量比 None 明示。"""
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def _prices(ticker, closes, vols=None):
    n = len(closes)
    dates = pd.bdate_range("2026-01-01", periods=n).strftime("%Y-%m-%d")
    return pd.DataFrame({"ticker": ticker, "date": dates, "close": closes,
                         "volume": vols or [1000] * n})


def test_unadjusted_jump_excluded_from_sr_board():
    from engines.support_resistance_board import (
        build_support_resistance_boards)
    # 8084 型：歷史高價未調整，單日 -90% 跳空後低價盤整，距壓力 ~880%
    bad = [100.0] * 60 + [10.2] * 70
    good = [50.0 + i * 0.01 for i in range(130)]
    df = pd.concat([_prices("8084", bad), _prices("2330", good)],
                   ignore_index=True)
    r = build_support_resistance_boards(df, names={"8084": "巨虹"})
    assert r["excluded_anomaly_unadjusted"] == 1
    assert r["anomaly_tickers"] == ["8084"]
    assert r["eligible"] == r["computable"] + 1
    for board in r["boards"].values():
        assert "8084" not in set(board.get("代號", []))


def test_normal_limit_moves_not_excluded():
    from engines.support_resistance_board import (
        build_support_resistance_boards)
    closes = [100.0] * 65 + [110.0] * 65  # 單日 +10% 漲停，正常
    r = build_support_resistance_boards(_prices("1001", closes))
    assert r["excluded_anomaly_unadjusted"] == 0
    assert r["computable"] == 1


def _good(code, **over):
    row = {"代號": code, "名稱": code, "收盤": 100.0, "日期": "2026-12-29",
           "trend_score": 85.0, "60日漲幅%": 15.0, "季線": 90.0,
           "乖離季線%": 11.1, "近20日均量": 2_000_000,
           "近20日均成交金額": 200_000_000, "量能倍數5對20": 1.8}
    row.update(over)
    return row


def test_liquidity_unverified_present_but_zero_excluded():
    from engines.operation_desk import select_picks
    # 4804 型：生產 scan 欄位存在但均量/均額為 0（算不出）→ 不放行
    rows = [_good("4804", 近20日均量=0, 近20日均成交金額=0), _good("1002")]
    picks, excluded = select_picks(rows, {}, return_excluded=True)
    for hz in ("波段", "長線"):
        assert [p["code"] for p in picks[hz]] == ["1002"], hz
    assert any("流動性未驗證排除" in e["reason"] for e in excluded)


def test_near_limit_up_none_change_pct_derived_from_prev_close():
    from engines.operation_desk import select_picks
    rows = [_good("1001"), _good("1002")]
    intra = {"1001": {"price": 109.8, "change_pct": None,
                      "prev_close": 100.0, "traded": True},
             "1002": {"price": 105.0, "change_pct": 5.0, "traded": True}}
    picks, excluded = select_picks(rows, intra, return_excluded=True)
    for hz in ("短線", "隔日沖", "波段", "長線"):
        assert "1001" not in [p["code"] for p in picks[hz]], hz
    assert any("近漲停不追" in e["reason"] for e in excluded)


def test_vol_ratio_none_displayed_explicitly():
    from engines.ui_ranking_workspace import (
        VOL_RATIO_MISSING, board_display_frame)
    board = pd.DataFrame({"代號": ["1", "2"], "量比20日": [None, 1.5],
                          "收盤": [10.0, 20.0]})
    out = board_display_frame(board)
    assert out.loc[0, "量比20日"] == VOL_RATIO_MISSING
    assert out.loc[1, "量比20日"] == 1.5
    assert pd.isna(board.loc[0, "量比20日"])  # 原始/CSV 不動


def test_version_and_guards():
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.11.7"' in app
    assert "min_logic_version=117" in app
    assert "min_logic_version=95" in app
    assert "v2.11.7" in (ROOT / "VERSION.txt").read_text(encoding="utf-8")
    sr = (ROOT / "engines/support_resistance_board.py").read_text(
        encoding="utf-8")
    assert "LOGIC_VERSION = 117" in sr
