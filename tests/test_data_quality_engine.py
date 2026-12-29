import json
import sqlite3
from datetime import date

import pandas as pd

from engines.data_quality_engine import DataQualityEngine
from research import event_inventory as ei


def _make_db(path, price_date="2026-10-13", directory_rows=1):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE stock_prices (ticker TEXT, date TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL)")
    conn.executemany(
        "INSERT INTO stock_prices VALUES (?, ?, ?, ?, ?, ?, ?)",
        [("2330", price_date, 100, 102, 99, 101, 1000), ("0050", price_date, 50, 52, 49, 51, 2000)],
    )
    conn.execute("""CREATE TABLE stock_directory (
        code TEXT, market TEXT, name TEXT, industry TEXT, is_etf INTEGER,
        yf_suffix TEXT, last_updated TEXT, etf_classification_status TEXT, etf_source TEXT,
        PRIMARY KEY (code, market)
    )""")
    if directory_rows:
        conn.execute("INSERT INTO stock_directory VALUES ('2330', 'listed', '台積電', '半導體業', 0, '.TW', '2026-10-14', 'official', 'test-fixture')")
    conn.execute("""CREATE TABLE shareholding_snapshot_history (
        date TEXT NOT NULL, code TEXT NOT NULL, large_holder_pct REAL,
        total_holders INTEGER, total_shares INTEGER, PRIMARY KEY(date, code)
    )""")
    conn.executemany("INSERT INTO shareholding_snapshot_history VALUES (?, ?, ?, ?, ?)", [
        ('2026-10-03', '2330', 45.1, 1000, 100000000),
        ('2026-10-10', '2330', 45.5, 999, 100000000),
    ])
    conn.execute("""CREATE TABLE data_source_sync (
        source_key TEXT PRIMARY KEY, status TEXT, last_attempt_at TEXT, last_success_at TEXT,
        record_count INTEGER, source_data_date TEXT, message TEXT
    )""")
    conn.commit()
    conn.close()


def test_data_quality_engine_reports_fresh_prices_and_consistent_summary(tmp_path):
    db = tmp_path / "test.db"
    _make_db(str(db))
    events = tmp_path / "events.csv"
    pd.DataFrame([
        {"ticker": "0050", "event_date": "2026-10-01", "is_etf": True, "etf_classification_source": "official_test_fixture"},
        {"ticker": "2330", "event_date": "2026-10-02", "is_etf": False, "etf_classification_source": "official_test_fixture"},
    ]).to_csv(events, index=False, encoding="utf-8-sig")
    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps({
        "total_events": 2,
        "date_range": ["2026-10-01", "2026-10-02"],
        "distinct_tickers_with_events": 2,
    }), encoding="utf-8")

    report = DataQualityEngine.inspect(
        db_path=str(db), event_csv_path=str(events), summary_json_path=str(summary),
        as_of=date(2026, 10, 14), max_price_age_days=7,
    )
    assert report["prices"]["rows"] == 2
    assert report["prices"]["age_days"] == 1
    assert report["research_events"]["summary_consistent"] is True
    assert report["status"] == "ok"


def test_data_quality_engine_detects_stale_prices_empty_directory_and_summary_mismatch(tmp_path):
    db = tmp_path / "test.db"
    _make_db(str(db), price_date="2026-07-31", directory_rows=0)
    events = tmp_path / "events.csv"
    pd.DataFrame([
        {"ticker": "0050", "event_date": "2026-10-01", "is_etf": None},
        {"ticker": "0050", "event_date": "2026-10-01", "is_etf": None},
    ]).to_csv(events, index=False, encoding="utf-8-sig")
    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps({"total_events": 1, "date_range": ["2026-10-01", "2026-10-01"],
                                  "distinct_tickers_with_events": 1}), encoding="utf-8")
    report = DataQualityEngine.inspect(
        db_path=str(db), event_csv_path=str(events), summary_json_path=str(summary),
        as_of=date(2026, 10, 14), max_price_age_days=7,
    )
    codes = {item["code"] for item in report["issues"]}
    assert report["status"] == "stale"
    assert "prices_stale" in codes
    assert "stock_directory_empty" in codes
    assert "event_csv_duplicates" in codes
    assert report["research_events"]["summary_consistent"] is True


def test_custom_event_summary_never_overwrites_production_summary(tmp_path, monkeypatch):
    production_summary = tmp_path / "production.json"
    production_summary.write_text('{"protected": true}', encoding="utf-8")
    custom_csv = tmp_path / "custom.csv"
    pd.DataFrame([
        {"ticker": "2330", "event_date": "2025-01-01", "volume_confirmed": True, "is_etf": None},
        {"ticker": "2330", "event_date": "2025-01-02", "volume_confirmed": False, "is_etf": None},
    ]).to_csv(custom_csv, index=False, encoding="utf-8-sig")
    monkeypatch.setattr(ei, "SUMMARY_JSON", str(production_summary))
    before = production_summary.read_text(encoding="utf-8")
    result = ei.summarize_events(str(custom_csv))
    assert result["total_events"] == 2
    assert result["etf_unknown_count"] == 2
    assert result["etf_event_pct"] is None
    assert production_summary.read_text(encoding="utf-8") == before


def test_summary_deduplicates_events_and_keeps_unknowns_explicit(tmp_path):
    events_csv = tmp_path / "events.csv"
    pd.DataFrame([
        {"ticker": "0050", "event_date": "2025-01-01", "volume_confirmed": "True", "is_etf": ""},
        {"ticker": "0050", "event_date": "2025-01-01", "volume_confirmed": "True", "is_etf": ""},
        {"ticker": "2330", "event_date": "2025-01-02", "volume_confirmed": "False", "is_etf": "False"},
    ]).to_csv(events_csv, index=False, encoding="utf-8-sig")
    summary = ei.summarize_events(str(events_csv), str(tmp_path / "custom_summary.json"))
    assert summary["total_events_raw"] == 3
    assert summary["total_events"] == 2
    assert summary["duplicate_event_rows"] == 1
    assert summary["etf_unknown_count"] == 1
    assert summary["etf_known_count"] == 1
    assert summary["etf_event_pct"] == 0.0


def test_ticker_event_writer_replaces_previous_events_without_duplicates(tmp_path, monkeypatch):
    path = tmp_path / "events.csv"
    monkeypatch.setattr(ei, "EVENTS_CSV", str(path))
    ei._write_ticker_events("0050", [{"ticker": "0050", "event_date": "2025-01-01", "x": 1}])
    ei._write_ticker_events("0050", [{"ticker": "0050", "event_date": "2025-01-01", "x": 2},
                                      {"ticker": "0050", "event_date": "2025-01-02", "x": 3}])
    result = pd.read_csv(path, dtype={"ticker": str})
    assert len(result) == 2
    assert result.loc[result["event_date"] == "2025-01-01", "x"].iloc[0] == 2
    ei._write_ticker_events("0050", [])
    assert pd.read_csv(path).empty


def test_full_universe_does_not_silently_fall_back_to_watchlist(monkeypatch):
    from engines.stock_directory_engine import StockDirectoryEngine
    monkeypatch.setattr(StockDirectoryEngine, "list_universe", staticmethod(lambda **kwargs: pd.DataFrame()))
    try:
        ei.get_universe("full")
    except RuntimeError as exc:
        assert "不再靜默退回" in str(exc)
    else:
        raise AssertionError("full universe 缺名錄時不應默默使用觀察名單")


def test_inventory_transient_failure_is_not_marked_processed(tmp_path, monkeypatch):
    from engines.data_engine import DataEngine
    from engines.scanner_engine import ScannerEngine

    events_path = tmp_path / "events.csv"
    checkpoint_path = tmp_path / "checkpoint.json"
    errors_path = tmp_path / "errors.csv"
    summary_path = tmp_path / "summary.json"
    monkeypatch.setattr(ei, "EVENTS_CSV", str(events_path))
    monkeypatch.setattr(ei, "CHECKPOINT_JSON", str(checkpoint_path))
    monkeypatch.setattr(ei, "ERRORS_CSV", str(errors_path))
    monkeypatch.setattr(ei, "SUMMARY_JSON", str(summary_path))
    monkeypatch.setattr(ScannerEngine, "DEFAULT_WATCHLIST", ["TEST1"])
    monkeypatch.setattr(DataEngine, "get_benchmark_data", staticmethod(lambda *args, **kwargs: pd.DataFrame()))
    monkeypatch.setattr(DataEngine, "get_stock_data", staticmethod(lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("temporary network failure"))))

    ei.run_inventory(scope="watchlist", resume=False, sleep_sec=0)
    state = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    assert state["processed_tickers"] == []
    assert state["failed_tickers"] == ["TEST1"]
    assert errors_path.exists()


def test_fresh_global_max_does_not_hide_stale_individual_ticker(tmp_path):
    db = tmp_path / "mixed_freshness.db"
    _make_db(str(db), price_date="2026-10-13", directory_rows=1)
    conn = sqlite3.connect(db)
    conn.execute("UPDATE stock_prices SET date='2026-08-31' WHERE ticker='0050'")
    conn.commit()
    conn.close()
    events = tmp_path / "events.csv"
    pd.DataFrame(columns=["ticker", "event_date", "is_etf"]).to_csv(events, index=False)
    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps({"total_events": 0, "date_range": None,
                                   "distinct_tickers_with_events": 0}), encoding="utf-8")

    report = DataQualityEngine.inspect(db_path=str(db), event_csv_path=str(events),
                                       summary_json_path=str(summary), as_of=date(2026, 10, 14),
                                       max_price_age_days=7)
    issue_codes = {item["code"] for item in report["issues"]}
    assert report["prices"]["age_days"] == 1
    assert report["prices"]["stale_ticker_count"] == 1
    # v2.9.99 分級：0050 為 ETF 且不在名錄，分列 info 不永久 DEGRADED
    assert report["prices"]["stale_etf_count"] == 1
    assert "stale_etf_tickers" in issue_codes
    assert report["status"] == "ok"


def test_future_global_price_date_is_flagged(tmp_path):
    db = tmp_path / "future.db"
    _make_db(str(db), price_date="2026-10-15", directory_rows=1)
    events = tmp_path / "events.csv"
    pd.DataFrame(columns=["ticker", "event_date", "is_etf"]).to_csv(events, index=False)
    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps({"total_events": 0, "date_range": None,
                                   "distinct_tickers_with_events": 0}), encoding="utf-8")
    report = DataQualityEngine.inspect(db_path=str(db), event_csv_path=str(events),
                                       summary_json_path=str(summary), as_of=date(2026, 10, 14))
    assert any(item["code"] == "price_date_future" for item in report["issues"])
    assert report["status"] == "degraded"


def test_duplicate_price_keys_are_reported(tmp_path):
    db = tmp_path / "duplicate_prices.db"
    _make_db(str(db), price_date="2026-10-13", directory_rows=1)
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO stock_prices SELECT * FROM stock_prices WHERE ticker='2330'")
    conn.commit()
    conn.close()
    events = tmp_path / "events.csv"
    pd.DataFrame(columns=["ticker", "event_date", "is_etf"]).to_csv(events, index=False)
    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps({"total_events": 0, "date_range": None,
                                   "distinct_tickers_with_events": 0}), encoding="utf-8")
    report = DataQualityEngine.inspect(db_path=str(db), event_csv_path=str(events),
                                       summary_json_path=str(summary), as_of=date(2026, 10, 14))
    assert report["prices"]["duplicate_ticker_date_groups"] == 1
    assert any(item["code"] == "duplicate_price_keys" for item in report["issues"])
    assert report["status"] == "degraded"


def test_missing_required_price_column_is_blocking_not_silent(tmp_path):
    db = tmp_path / "bad_schema.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE stock_prices (ticker TEXT, date TEXT, open REAL, high REAL, low REAL, close REAL)")
    conn.execute("INSERT INTO stock_prices VALUES ('2330', '2026-10-13', 100, 102, 99, 101)")
    conn.execute("CREATE TABLE stock_directory (code TEXT, is_etf INTEGER)")
    conn.commit()
    conn.close()
    events = tmp_path / "events.csv"
    pd.DataFrame(columns=["ticker", "event_date", "is_etf"]).to_csv(events, index=False)
    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps({"total_events": 0, "date_range": None,
                                   "distinct_tickers_with_events": 0}), encoding="utf-8")
    report = DataQualityEngine.inspect(db_path=str(db), event_csv_path=str(events),
                                       summary_json_path=str(summary), as_of=date(2026, 10, 14))
    assert "volume" in report["prices"]["missing_required_columns"]
    assert any(item["code"] == "price_schema_invalid" for item in report["issues"])
    assert report["status"] == "blocked"


def test_data_quality_engine_detects_corrupted_decision_journal(tmp_path):
    from engines.decision_audit_engine import DecisionAuditEngine

    db = tmp_path / "test.db"
    _make_db(str(db), price_date="2026-10-13", directory_rows=1)
    events = tmp_path / "events.csv"
    pd.DataFrame(columns=["ticker", "event_date", "is_etf"]).to_csv(events, index=False)
    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps({"total_events": 0, "date_range": None,
                                  "distinct_tickers_with_events": 0}), encoding="utf-8")
    journal = tmp_path / "decision_journal.jsonl"
    DecisionAuditEngine.append_snapshot(
        "2330", {"date": "2026-10-13", "close": 100},
        {"decision": "WATCH", "votes": {}, "market_data_freshness": "fresh"},
        path=str(journal),
    )
    journal.write_text(journal.read_text(encoding="utf-8").replace("WATCH", "BUY READY"), encoding="utf-8")
    report = DataQualityEngine.inspect(
        db_path=str(db), event_csv_path=str(events), summary_json_path=str(summary),
        decision_journal_path=str(journal), as_of=date(2026, 10, 14),
    )
    codes = {item["code"] for item in report["issues"]}
    assert report["decision_journal"]["integrity"] == "failed"
    assert "decision_journal_integrity_failed" in codes
    assert report["status"] == "blocked"
