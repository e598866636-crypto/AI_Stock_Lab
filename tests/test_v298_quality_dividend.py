# -*- coding: utf-8 -*-
"""v2.10.3 追加：品質過期檔分級（不永久 DEGRADED）＋ t187ap45 股利修復。

股利 fixture 依 2026-12-29 實測 t187ap45_L 真實欄位構造（2330
股利年度 115 第1~3季、期別皆 1、董事會分派日遞增、無除息日欄）。
"""
import json
import sqlite3
from datetime import date

import pandas as pd

from engines.data_quality_engine import DataQualityEngine


def _make_db(path, prices, directory):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE stock_prices (ticker TEXT, date TEXT,"
                 " open REAL, high REAL, low REAL, close REAL, volume REAL)")
    conn.executemany("INSERT INTO stock_prices VALUES (?,?,100,102,99,101,1000)",
                     prices)
    conn.execute("""CREATE TABLE stock_directory (
        code TEXT, market TEXT, name TEXT, industry TEXT, is_etf INTEGER,
        yf_suffix TEXT, last_updated TEXT, etf_classification_status TEXT,
        etf_source TEXT, PRIMARY KEY (code, market))""")
    conn.executemany(
        "INSERT INTO stock_directory VALUES (?, 'listed', ?, '半導體業', ?,"
        " '.TW', '2026-12-28', 'official', 'test-fixture')", directory)
    conn.execute("""CREATE TABLE shareholding_snapshot_history (
        date TEXT NOT NULL, code TEXT NOT NULL, large_holder_pct REAL,
        total_holders INTEGER, total_shares INTEGER,
        PRIMARY KEY(date, code))""")
    conn.executemany(
        "INSERT INTO shareholding_snapshot_history VALUES (?,?,?,?,?)",
        [("2026-12-19", "2330", 45.0, 1000, 100000000),
         ("2026-12-26", "2330", 45.5, 999, 100000000)])
    conn.execute("""CREATE TABLE data_source_sync (
        source_key TEXT PRIMARY KEY, status TEXT, last_attempt_at TEXT,
        last_success_at TEXT, record_count INTEGER, source_data_date TEXT,
        message TEXT)""")
    conn.commit()
    conn.close()


def _inspect(tmp_path, prices, directory):
    db = tmp_path / "q.db"
    _make_db(str(db), prices, directory)
    events = tmp_path / "events.csv"
    pd.DataFrame(columns=["ticker", "event_date", "is_etf"]).to_csv(
        events, index=False)
    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps(
        {"total_events": 0, "date_range": None,
         "distinct_tickers_with_events": 0}), encoding="utf-8")
    return DataQualityEngine.inspect(
        db_path=str(db), event_csv_path=str(events),
        summary_json_path=str(summary), as_of=date(2026, 12, 29),
        max_price_age_days=7)


def _issue(report, code):
    return next((i for i in report["issues"] if i["code"] == code), None)


FRESH, STALE = "2026-12-28", "2026-12-01"


def test_single_actionable_stale_is_info_and_resync_listed(tmp_path):
    report = _inspect(
        tmp_path,
        [("2330", STALE), ("2317", FRESH)],
        [("2330", "台積電", 0), ("2317", "鴻海", 0)])
    assert report["prices"]["stale_actionable_count"] == 1
    assert report["prices"]["stale_resync_recommended"] is True
    assert report["prices"]["stale_resync_tickers"] == ["2330"]
    issue = _issue(report, "stale_tickers_found")
    assert issue["severity"] == "info"  # 單檔可能停牌，不永久 DEGRADED
    assert "補同步" in issue["message"]
    assert report["status"] == "ok"


def test_stale_not_in_directory_and_etf_excluded_info(tmp_path):
    report = _inspect(
        tmp_path,
        [("2330", FRESH), ("9999", STALE), ("0050", STALE)],
        [("2330", "台積電", 0)])
    assert report["prices"]["stale_excluded_not_in_directory_count"] == 1
    assert report["prices"]["stale_etf_count"] == 1
    assert report["prices"]["stale_actionable_count"] == 0
    assert report["prices"]["stale_resync_recommended"] is False
    assert _issue(report, "stale_tickers_excluded_not_in_directory"
                  )["severity"] == "info"
    assert "9999" in _issue(
        report, "stale_tickers_excluded_not_in_directory")["message"]
    assert _issue(report, "stale_etf_tickers")["severity"] == "info"
    assert report["status"] == "ok"


def test_many_actionable_stale_is_warning_degraded(tmp_path):
    codes = ["2330", "2317", "2454", "2303"]
    report = _inspect(
        tmp_path,
        [(c, STALE) for c in codes] + [("1101", FRESH)],
        [(c, c, 0) for c in codes + ["1101"]])
    assert report["prices"]["stale_actionable_count"] == 4
    assert _issue(report, "stale_tickers_found")["severity"] == "warning"
    assert report["status"] == "degraded"


def test_stale_invalid_date_stays_warning(tmp_path):
    report = _inspect(
        tmp_path,
        [("2330", "not-a-date"), ("2317", FRESH)],
        [("2330", "台積電", 0), ("2317", "鴻海", 0)])
    assert report["prices"]["stale_invalid_date_count"] == 1
    assert _issue(report, "stale_ticker_date_invalid")["severity"] == "warning"
    assert report["status"] == "degraded"


# ---------- t187ap45 股利分派 ----------

def _policy_row(code, season, board, cash, legal="0.0", capital="0.0"):
    return {
        "出表日期": "1151228", "公司代號": code, "公司名稱": "台積電",
        "決議（擬議）進度": "董事會決議", "股利年度": "115",
        "股利所屬年(季)度": season, "股利所屬期間": "1150701~1150930",
        "期別": "1", "董事會（擬議）股利分派日": board, "股東會日期": "",
        "股東配發-盈餘分配之現金股利(元/股)": cash,
        "股東配發-法定盈餘公積發放之現金(元/股)": legal,
        "股東配發-資本公積發放之現金(元/股)": capital,
        "股東配發-股東配發之現金(股利)總金額(元)": "233391284730",
        "股東配發-盈餘轉增資配股(元/股)": "0.5",
    }


def test_dividend_policy_real_fields_latest_quarter_wins():
    from engines.official_fundamentals import parse_dividend_policy_rows
    rows = [  # 實測 payload 順序：第3季、第2季、第1季
        _policy_row("2330", "第3季", "1151110", "9.00000000"),
        _policy_row("2330", "第2季", "1150811", "7.00000137"),
        _policy_row("2330", "第1季", "1150512", "7.00000137"),
        _policy_row("1101", "年度", "1150311", "1.0",
                    legal="0.2", capital="0.3"),
    ]
    parsed = parse_dividend_policy_rows(rows)
    assert parsed["2330"]["cash_dividend_policy"] == 9.0
    assert parsed["2330"]["dividend_period"] == "第3季"
    assert parsed["2330"]["dividend_board_date"] == "1151110"
    assert parsed["2330"]["ex_date_policy"] is None  # 官方無除息日欄
    # 法定/資本公積現金計入；總金額與轉增資配股不誤入
    assert parsed["1101"]["cash_dividend_policy"] == 1.5


def test_dividend_card_2330_cash_shows_ex_date_missing_explicit():
    from engines.dividend_card import build_dividend_card
    from engines.official_fundamentals import parse_dividend_policy_rows
    parsed = parse_dividend_policy_rows(
        [_policy_row("2330", "第3季", "1151110", "9.0")])
    card = build_dividend_card(
        {"dividend_yield_pct": 1.04, **parsed["2330"]}, 1500.0)
    assert card["cash_dividend"] == 9.0
    assert "115 第3季" in card["cash_dividend_basis"]
    assert card["ex_date"] is None and card["ex_date_iso"] is None
    assert any("t187ap45 無除息日欄" in m for m in card["missing"])


def test_official_cache_empty_result_short_ttl(monkeypatch):
    from engines import official_fundamentals as of
    calls = []
    now = [1000.0]
    monkeypatch.setattr(of.time, "time", lambda: now[0])
    of._CACHE.pop("test_empty", None)
    try:
        assert of._cached("test_empty", lambda: calls.append(1) or {}) == {}
        assert of._cached("test_empty", lambda: calls.append(1) or {"a": 1}) == {}
        now[0] += of._EMPTY_CACHE_TTL + 1
        assert of._cached("test_empty",
                          lambda: calls.append(1) or {"a": 1}) == {"a": 1}
        assert len(calls) == 2  # 空結果 60 秒後重抓，不毒化 30 分鐘
    finally:
        of._CACHE.pop("test_empty", None)


def test_get_official_fundamentals_merges_dividend_policy(monkeypatch):
    from engines import official_fundamentals as of

    def fake_fetch(url, timeout=20):
        if "t187ap45_L" in url:
            return [_policy_row("2330", "第3季", "1151110", "9.0")]
        if "t187ap45_O" in url:
            raise ValueError("TPEx 回 HTML 非 JSON")
        if "BWIBBU_ALL" in url:
            return [{"Code": "2330", "PEratio": "20", "DividendYield": "1.04",
                     "PBratio": "5", "Date": "1151228"}]
        return []

    monkeypatch.delenv("TQAI_DISABLE_OFFICIAL_FUNDAMENTALS", raising=False)
    monkeypatch.setattr(of, "_fetch_json", fake_fetch)
    saved = dict(of._CACHE)
    of._CACHE.clear()
    try:
        out = of.get_official_fundamentals("2330")
    finally:
        of._CACHE.clear()
        of._CACHE.update(saved)
    assert out["status"] == "ok"
    assert out["cash_dividend_policy"] == 9.0
    assert out["dividend_period"] == "第3季"
