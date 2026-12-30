# -*- coding: utf-8 -*-
"""v2.9.97：市場寬度、類股 RS、處置出關倒數。"""
from datetime import date, timedelta
from pathlib import Path

from engines.market_breadth import (LOGIC_VERSION, compute_breadth,
                                    compute_sector_rs)
from engines.notice_disposal import (badge_for, disposal_countdown_label,
                                     trading_days_remaining)

ROOT = Path(__file__).resolve().parent.parent


def _rows(n_days=80):
    rows = []
    start = date(2026, 9, 1)
    days = []
    d = start
    while len(days) < n_days:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    # 2330 緩漲、2317 緩跌、1101 平盤、9999 落後（最後一日缺）
    for i, day in enumerate(days):
        rows.append(("2330", day.isoformat(), 100 + i))
        rows.append(("2317", day.isoformat(), 200 - i))
        rows.append(("1101", day.isoformat(), 50.0))
        if i < n_days - 1:
            rows.append(("9999", day.isoformat(), 10 + i))
    return rows, days


def test_breadth_counts_and_lagging_exclusion():
    rows, days = _rows()
    b = compute_breadth(rows)
    assert LOGIC_VERSION >= 97
    assert b["status"] == "ok"
    assert b["representative_date"] == days[-1].isoformat()
    assert b["universe"] == 3 and b["lagging_excluded"] == 1
    assert b["up"] == 1 and b["down"] == 1 and b["flat"] == 1
    assert b["above_ma_denominator"][60] == 3
    assert 0 <= b["above_ma_pct"][60] <= 100
    assert b["new_high_250"] >= 1 and b["new_low_250"] >= 1
    assert b["sample_days"] == 80
    assert b["ma60_pct_sample_percentile"] is not None
    assert len(b["ad_history"]) == 80


def test_breadth_empty_and_stricter_universe_subset():
    assert compute_breadth([])["status"] == "empty"
    rows, _ = _rows()
    only_up = [r for r in rows if r[0] == "2330"]
    b = compute_breadth(only_up)
    assert b["universe"] == 1 and b["up"] == 1 and b["down"] == 0


def test_sector_rs_quadrant_and_sort():
    rows, days = _rows(80)
    # 半導體 3 檔強漲、塑膠 3 檔弱跌
    extra = []
    for code, base, step in [("2454", 100, 2), ("2303", 50, 1),
                             ("3711", 80, 1.5), ("1301", 90, -0.5),
                             ("1303", 70, -0.4), ("1326", 60, -0.3)]:
        for i, day in enumerate(days):
            extra.append((code, day.isoformat(), base + step * i))
    industry = {"2454": "半導體", "2303": "半導體", "3711": "半導體",
                "1301": "塑膠", "1303": "塑膠", "1326": "塑膠"}
    bench = [(day.isoformat(), 1000 + i * 0.5) for i, day in enumerate(days)]
    rs = compute_sector_rs(extra, industry, benchmark_rows=bench)
    assert [r["industry"] for r in rs] == ["半導體", "塑膠"]
    assert rs[0]["rs20"] > 0 > rs[1]["rs20"]
    assert rs[0]["benchmark"] == "加權指數"
    assert rs[0]["quadrant"] in ("領漲", "轉弱")
    # 無基準時明示 universe 中位數
    rs2 = compute_sector_rs(extra, industry)
    assert rs2[0]["benchmark"] == "universe中位數"
    # 成分不足 3 檔不列
    assert compute_sector_rs(extra[:80], {"2454": "半導體"}) == []


def test_disposal_countdown_trading_days():
    # 2026-12-24 週四；迄 12-28 週一：交易日 25(五,假日?) 以日曆為準
    n = trading_days_remaining(date(2026, 12, 28), date(2026, 12, 24))
    assert n is not None and 0 <= n <= 2
    assert trading_days_remaining(date(2026, 12, 24),
                                  date(2026, 12, 24)) == 0
    assert trading_days_remaining(None, date(2026, 12, 24)) is None
    row = {"period_start": date(2026, 12, 21),
           "period_end": date(2026, 12, 24)}
    assert "今日處置最後一日" in disposal_countdown_label(
        row, date(2026, 12, 24))
    assert "已出關" in disposal_countdown_label(row, date(2026, 12, 29))
    assert "將開始" in disposal_countdown_label(row, date(2026, 12, 18))
    data = {"attention": {}, "missing": [],
            "disposal": {"2317": [row]}}
    assert badge_for("2317", data, date(2026, 12, 24)) == \
        "🔴 處置中（今日最後一日）"


def test_version_and_dashboard_wiring():
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.12.3"' in app
    dash = (ROOT / "engines/ui_dashboard_workspace.py").read_text(
        encoding="utf-8")
    assert "_render_breadth_rs" in dash and "LOGIC_VERSION = 97" in dash
    assert (ROOT / "VERSION.txt").read_text(encoding="utf-8").strip() == \
        "TQAI Pro Enterprise v2.12.3"


def test_quarantine_grading_info_not_degraded(tmp_path):
    import sqlite3
    db = tmp_path / "q.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE stock_prices (ticker TEXT, date TEXT, "
                 "open REAL, high REAL, low REAL, close REAL, volume REAL)")
    conn.execute("INSERT INTO stock_prices VALUES "
                 "('2330','2026-12-24',100,101,99,100,1000)")
    conn.execute("CREATE TABLE data_quality_quarantine (id INTEGER PRIMARY KEY,"
                 "source_table TEXT,ticker TEXT,date TEXT,payload_json TEXT,"
                 "reasons_json TEXT,payload_sha256 TEXT,quarantined_at TEXT,"
                 "restoration_state TEXT)")
    conn.execute("INSERT INTO data_quality_quarantine VALUES "
                 "(1,'stock_prices','9999','2026-12-24','{}','[]','x',"
                 "'2026-12-29','awaiting_source_refresh')")
    conn.commit(); conn.close()
    from engines.data_quality_engine import DataQualityEngine
    report = DataQualityEngine.inspect(db_path=str(db), as_of=date(2026,12,29))
    issues = {i["code"]: i for i in report.get("issues", [])}
    if "quarantined_ohlcv_pending_source" in issues:
        assert issues["quarantined_ohlcv_pending_source"]["severity"] == "info"


def test_replace_quarantined_unmatchable_counted(tmp_path):
    import sqlite3
    db = tmp_path / "q2.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE stock_prices (ticker TEXT, date TEXT, "
                 "open REAL, high REAL, low REAL, close REAL, volume REAL, "
                 "is_intraday_estimate INTEGER DEFAULT 0)")
    conn.execute("CREATE TABLE data_quality_quarantine (id INTEGER PRIMARY KEY,"
                 "source_table TEXT,ticker TEXT,date TEXT,payload_json TEXT,"
                 "reasons_json TEXT,payload_sha256 TEXT,quarantined_at TEXT,"
                 "restoration_state TEXT)")
    conn.execute("INSERT INTO data_quality_quarantine VALUES "
                 "(1,'stock_prices','','bad-date','{}','[]','x',"
                 "'2026-12-29','awaiting_source_refresh')")
    conn.commit(); conn.close()
    from engines.official_close_backfill import \
        replace_quarantined_with_official
    res = replace_quarantined_with_official(db_path=str(db))
    assert res["awaiting"] == 1 and res["unmatchable"] == 1
    assert res["replaced"] == 0


def test_dividend_policy_parse_and_card_fallback():
    from engines.dividend_card import build_dividend_card
    from engines.official_fundamentals import parse_dividend_policy_rows
    rows = [
        {"公司代號": "2330", "股利年度": "114", "期別": "第3季",
         "股東股利-現金股利（元/股）": "5.0",
         "股東股利-法定盈餘公積現金股利（元/股）": "0",
         "除息交易日": "1151216"},
        {"公司代號": "2330", "股利年度": "114", "期別": "第2季",
         "股東股利-現金股利（元/股）": "4.5"},
        {"公司代號": "9999", "股利年度": "114"},
    ]
    parsed = parse_dividend_policy_rows(rows)
    assert parsed["2330"]["cash_dividend_policy"] == 5.0
    assert "9999" not in parsed  # 無現金股利不編造
    card = build_dividend_card(
        {"dividend_yield_pct": None, **parsed["2330"]}, 2120.0)
    assert card["cash_dividend"] == 5.0
    assert "t187ap45" in card["cash_dividend_basis"]
    assert card["fill_gain_pct"] is not None
