"""v2.12.0：九榜共用異常排除、8084型深回撤、排除代號前20標示。"""
import pathlib
import pandas as pd
from engines.anomaly_filter import anomaly_reason, anomaly_tickers_label, LOGIC_VERSION
from engines.drawdown_recovery_board import build_drawdown_recovery_boards
from engines.anomaly_board import build_anomaly_board
from engines.momentum_streak_board import build_momentum_streak_boards
ROOT = pathlib.Path(__file__).resolve().parents[1]

def _rows(ticker, closes, vol=1000):
    return [{"ticker": ticker, "date": f"2026-{(i//28)+1:02d}-{(i%28)+1:02d}",
             "open": c, "high": c*1.01, "low": c*0.99, "close": c,
             "volume": vol} for i, c in enumerate(closes)]

def _prices():
    rows = _rows("1111", [100.0]*180)
    # 8084型：緩跌至前高1/11（單日皆<11%），深回撤-91%
    rows += _rows("8084", [61.5 - i*0.31 for i in range(180)], vol=0)
    return pd.DataFrame(rows)

def test_8084_type_excluded_all_boards():
    assert anomaly_reason([61.5 - i*0.31 for i in range(180)])
    for build in (build_drawdown_recovery_boards, build_anomaly_board,
                  build_momentum_streak_boards):
        r = build(_prices())
        assert r["eligible"] == 2 and r["computable"] == 1, build.__name__
        assert r["excluded_anomaly_unadjusted"] == 1
        assert r["anomaly_tickers"] == ["8084"]
        for b in r["boards"].values():
            assert "8084" not in set(b.get("代號", []))

def test_label_first20():
    tickers = [str(1000+i) for i in range(63)]
    label = anomaly_tickers_label(tickers, 63)
    assert label.startswith("（前20檔：1000") and "1019）" in label
    assert anomaly_tickers_label(["8084"], 1) == "（8084）"
    assert anomaly_tickers_label([], 0) == ""

def test_wiring():
    assert LOGIC_VERSION == 120
    ui = (ROOT/"engines/ui_ranking_workspace.py").read_text(encoding="utf-8")
    assert "LOGIC_VERSION = 120" in ui and "_anomaly_caption" in ui
    app = (ROOT/"app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.12.0"' in app and "min_logic_version=120" in app
    assert "v2.12.0" in (ROOT/"VERSION.txt").read_text(encoding="utf-8")
