# -*- coding: utf-8 -*-
"""v2.11.4：母體/計數一致性。"""
import pandas as pd


def _prices(n=130, incomplete=False):
    dates = pd.bdate_range("2026-06-01", periods=n).strftime("%Y-%m-%d")
    rows = []
    for t in ("1111", "2222"):
        for i, d in enumerate(dates):
            o = None if (incomplete and t == "2222" and i >= n - 2) else 10.0
            rows.append({"ticker": t, "date": d, "open": o, "high": 10.5,
                         "low": 9.5, "close": 10.2, "volume": 1000})
    return pd.DataFrame(rows)


def test_candlestick_universe_by_close_bars():
    from engines.candlestick_board import build_candlestick_boards
    r = build_candlestick_boards(_prices(incomplete=True))
    assert r["eligible"] == 2          # 與其他榜同口徑（收盤K≥120）
    assert r["computable"] == 1
    assert r["excluded_incomplete_ohlc"] == 1
    assert set(r["counts"]) == set(r["boards"])


def test_volume_universe_by_close_bars():
    from engines.volume_event_board import build_volume_event_boards
    r = build_volume_event_boards(_prices(incomplete=True))
    assert r["eligible"] == 2
    assert r["computable"] == 1
    assert r["excluded_incomplete_ohlc"] == 1


def test_anomaly_counts_present():
    from engines.anomaly_board import build_anomaly_board, LOGIC_VERSION
    assert LOGIC_VERSION >= 114
    r = build_anomaly_board(_prices())
    assert r["eligible"] == 2
    assert all(k in r["counts"] for k in r["boards"])


def test_industry_cache_index_caliber():
    from engines.industry_heatmap import (build_industry_heatmap,
                                          classify_cache_exclusions)
    cache = pd.DataFrame({"ticker": ["^TWII", "2330", "2317"],
                          "bars": [300, 300, 300]})
    scan = pd.DataFrame({"代號": ["2330", "2317"], "trend_score": [80, 60],
                         "狀態": ["強勢", "中性"], "60日漲幅%": [5.0, 1.0]})
    directory = pd.DataFrame({"code": ["2330", "2317"],
                              "industry": ["半導體", "電子"],
                              "is_etf": [0, 0]})
    cov = classify_cache_exclusions(cache, scan, directory)
    assert cov["cache_total"] == 3
    assert cov["cache_index_count"] == 1
    assert cov["cache_total_excl_index"] == 2
    heat = build_industry_heatmap(scan, directory, cache_coverage=cov)
    assert "含指數 1 檔" in heat["coverage"]["note"]
    assert "不含指數 2 檔" in heat["coverage"]["note"]


def test_qfii_accumulating_counts(tmp_path):
    from engines.snapshot_schedule import (board_snapshot_changes,
                                           record_qfii_snapshot)
    db = str(tmp_path / "t.db")
    record_qfii_snapshot([{"code": "2330", "name": "台積電",
                           "foreign_shares": 100, "foreign_pct": 70.0}],
                         snapshot_date="2026-12-29", db_path=db)
    r = board_snapshot_changes("qfii", db_path=db)
    assert r["status"] == "accumulating"
    assert r["snapshot_counts"] == {"2026-12-29": 1}
    assert r["compared"] == 0 and r["rows"] == []
