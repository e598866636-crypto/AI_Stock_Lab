# -*- coding: utf-8 -*-
"""v2.10.3 RS線領先榜/漲跌量比/HV百分位/月營收快照/文案統一。"""
import pathlib

import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _prices():
    dates = pd.bdate_range("2025-01-01", periods=300).strftime("%Y-%m-%d")
    rows = []
    for i, d in enumerate(dates):
        rows.append({"ticker": "^TWII", "date": d, "open": 100,
                     "high": 101, "low": 99, "close": 100.0, "volume": 1000})
        # 強勢股：緩漲後回檔，RS創高但距52週高>3%
        c = 100 + i * 0.5 if i < 280 else 240 - (i - 279) * 0.8
        rows.append({"ticker": "2330", "date": d, "open": c, "high": c + 1,
                     "low": c - 1, "close": float(c),
                     "volume": 2000 if i % 2 == 0 else 500})
        rows.append({"ticker": "1101", "date": d, "open": 50, "high": 51,
                     "low": 49, "close": 50.0, "volume": 1000})
    return pd.DataFrame(rows)


def test_rs_line_boards():
    from engines.rs_line_board import build_rs_line_boards
    out = build_rs_line_boards(_prices(), names={"2330": "台積電"})
    assert out["benchmark_ok"] and out["eligible"] == 2
    assert out["excluded_nonrep"] == 0
    for board in out["boards"].values():
        assert "HV百分位" in board.columns or board.empty


def test_rs_line_no_benchmark():
    from engines.rs_line_board import build_rs_line_boards
    df = _prices()
    out = build_rs_line_boards(df[df["ticker"] != "^TWII"])
    assert out["benchmark_ok"] is False


def test_revenue_snapshot_idempotent(tmp_path):
    from engines.snapshot_schedule import record_revenue_snapshot
    db = str(tmp_path / "t.db")
    rows = {"2330": {"name": "台積電", "revenue_month": "11511",
                     "monthly_revenue_thousand": 1000.0,
                     "revenue_mom_pct": 1.0, "revenue_yoy_pct": 20.0,
                     "revenue_cum_yoy_pct": 15.0}}
    r1 = record_revenue_snapshot(rows, db_path=db)
    r2 = record_revenue_snapshot(rows, db_path=db)
    assert r1["inserted"] == 1 and r2["inserted"] == 0
    assert r2["months_accumulated"] == 1


def test_wording_and_version():
    ui = (ROOT / "engines/ui_ranking_workspace.py").read_text(encoding="utf-8")
    assert "非代表日排除" in ui and "日期落後排除" not in ui
    assert "LOGIC_VERSION = 119" in ui
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.11.9"' in app
    for f in ("engines/momentum_engine.py", "engines/strategy_engine.py"):
        assert "假突破假突破" not in (ROOT / f).read_text(encoding="utf-8")
