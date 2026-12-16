import json
import sqlite3

from engines.db_engine import DatabaseEngine
from engines.data_maintenance_engine import DataMaintenanceEngine
from engines.data_quality_engine import DataQualityEngine


def _db_with_rows(path):
    conn = DatabaseEngine.get_connection(str(path))
    conn.executemany(
        "INSERT INTO stock_prices (ticker,date,open,high,low,close,volume,is_intraday_estimate) VALUES (?,?,?,?,?,?,?,0)",
        [
            ("2330", "2026-10-12", 100, 110, 99, 108, 1000),
            # One bad unique row has two reasons: the high is invalid and volume is negative.
            ("2330", "2026-10-13", 100, 90, 95, 100, -1),
        ],
    )
    conn.execute("INSERT OR REPLACE INTO sync_metadata (ticker,resolved_symbol,last_updated,row_count) VALUES ('2330','2330.TW','2026-10-13',2)")
    conn.commit()
    conn.close()


def test_audit_counts_unique_bad_rows_separately_from_overlapping_reasons(tmp_path):
    db = tmp_path / "prices.db"
    _db_with_rows(db)
    audit = DataMaintenanceEngine.audit_ohlcv_rows(str(db))
    assert audit["invalid_unique_rows"] == 1
    assert audit["category_counts"]["ohlc_relationship_invalid"] == 1
    assert audit["category_counts"]["volume_negative"] == 1
    assert len(audit["examples"]) == 1
    assert len(audit["examples"][0]["reasons"]) == 2


def test_quarantine_preserves_original_payload_and_removes_only_invalid_rows(tmp_path):
    db = tmp_path / "prices.db"
    _db_with_rows(db)
    result = DataMaintenanceEngine.quarantine_invalid_ohlcv(str(db))
    assert result["quarantined_rows"] == 1
    conn = sqlite3.connect(db)
    try:
        active = conn.execute("SELECT ticker,date FROM stock_prices").fetchall()
        archived = conn.execute("SELECT ticker,date,payload_json,reasons_json,payload_sha256 FROM data_quality_quarantine").fetchall()
    finally:
        conn.close()
    assert active == [("2330", "2026-10-12")]
    assert len(archived) == 1
    assert json.loads(archived[0][2])["high"] == 90
    assert set(json.loads(archived[0][3])) == {"ohlc_relationship_invalid", "volume_negative"}
    assert len(archived[0][4]) == 64
    assert DataMaintenanceEngine.audit_ohlcv_rows(str(db)[0:] )["invalid_unique_rows"] == 0


def test_data_quality_reports_one_invalid_unique_row_not_sum_of_reasons(tmp_path):
    db = tmp_path / "prices.db"
    _db_with_rows(db)
    report = DataQualityEngine.inspect(db_path=str(db), event_csv_path=str(tmp_path / "absent.csv"),
                                       summary_json_path=str(tmp_path / "absent.json"))
    quality = report["prices"]["ohlcv_quality"]
    assert quality["invalid_unique_rows"] == 1
    assert sum(quality["invalid_reason_counts"].values()) > quality["invalid_unique_rows"]
    assert any(item["code"] == "ohlcv_integrity_failed" for item in report["issues"])


def test_repair_without_source_quarantines_unresolved_row_and_reports_it(tmp_path):
    db = tmp_path / "prices.db"
    _db_with_rows(db)
    result = DataMaintenanceEngine.repair_invalid_ohlcv(str(db), refresh_from_source=False)
    assert result["before_invalid_rows"] == 1
    assert result["after_invalid_rows"] == 0
    assert result["quarantine"]["quarantined_rows"] == 1
    assert "data_quality_quarantine" == result["quarantine"]["archive_table"]


def test_repair_archives_original_before_refresh_and_marks_source_replaced(tmp_path, monkeypatch):
    import pandas as pd
    from engines.data_engine import DataEngine

    db = tmp_path / "prices.db"
    _db_with_rows(db)
    clean_source = pd.DataFrame([{
        "date": pd.Timestamp("2026-10-13"), "open": 99.0, "high": 103.0,
        "low": 98.0, "close": 101.0, "volume": 3000.0,
    }])
    monkeypatch.setattr(DataEngine, "get_stock_data", staticmethod(lambda ticker, use_cache=False: clean_source.copy()))
    result = DataMaintenanceEngine.repair_invalid_ohlcv(str(db), refresh_from_source=True)
    assert result["before_invalid_rows"] == 1
    assert result["prearchive"]["archived_original_rows"] == 1
    assert result["source_replacement"]["source_replaced_archives"] == 1
    conn = sqlite3.connect(db)
    try:
        state = conn.execute("SELECT restoration_state,payload_json FROM data_quality_quarantine").fetchone()
        active = conn.execute("SELECT high,close,volume FROM stock_prices WHERE ticker='2330' AND date='2026-10-13'").fetchone()
    finally:
        conn.close()
    assert state[0] == "source_replaced"
    assert json.loads(state[1])["high"] == 90
    assert active == (103.0, 101.0, 3000.0)
    assert result["after_invalid_rows"] == 0


def test_manual_restore_requires_corrected_valid_values(tmp_path):
    import pytest
    db = tmp_path / "prices.db"
    _db_with_rows(db)
    DataMaintenanceEngine.quarantine_invalid_ohlcv(str(db))
    conn = sqlite3.connect(db)
    try:
        archive_id = conn.execute("SELECT id FROM data_quality_quarantine").fetchone()[0]
    finally:
        conn.close()
    with pytest.raises(ValueError):
        DataMaintenanceEngine.restore_quarantined_row(archive_id, {
            "ticker": "2330", "date": "2026-10-13", "open": 100,
            "high": 90, "low": 95, "close": 100, "volume": 1000,
        }, db_path=str(db))
    result = DataMaintenanceEngine.restore_quarantined_row(archive_id, {
        "ticker": "2330", "date": "2026-10-13", "open": 100,
        "high": 102, "low": 95, "close": 100, "volume": 1000,
    }, db_path=str(db))
    assert result["status"] == "restored"
    assert DataMaintenanceEngine.audit_ohlcv_rows(str(db))["invalid_unique_rows"] == 0


def test_manual_restore_parses_string_false_as_false(tmp_path):
    db = tmp_path / "prices.db"
    _db_with_rows(db)
    DataMaintenanceEngine.quarantine_invalid_ohlcv(str(db))
    conn = sqlite3.connect(db)
    try:
        archive_id = conn.execute("SELECT id FROM data_quality_quarantine").fetchone()[0]
    finally:
        conn.close()
    DataMaintenanceEngine.restore_quarantined_row(archive_id, {
        "ticker": "2330", "date": "2026-10-13", "open": 100,
        "high": 102, "low": 95, "close": 100, "volume": 1000,
        "is_intraday_estimate": "false",
    }, db_path=str(db))
    conn = sqlite3.connect(db)
    try:
        value = conn.execute("SELECT is_intraday_estimate FROM stock_prices WHERE ticker='2330' AND date='2026-10-13'").fetchone()[0]
    finally:
        conn.close()
    assert value == 0


def test_list_quarantine_returns_readable_rows_and_state_counts(tmp_path):
    db = tmp_path / "quarantine_list.db"
    _db_with_rows(db)
    DataMaintenanceEngine.quarantine_invalid_ohlcv(str(db))
    result = DataMaintenanceEngine.list_quarantine(str(db), limit=10)
    assert result["exists"] is True
    assert result["total_rows"] == 1
    assert result["returned_rows"] == 1
    row = result["rows"][0]
    assert row["ticker"] == "2330"
    assert row["date"] == "2026-10-13"
    assert "ohlc_relationship_invalid" in row["reasons"]
    assert len(row["payload_sha256"]) == 64
    assert result["state_counts"]["awaiting_source_refresh"] == 1


def test_legacy_stock_prices_schema_without_intraday_flag_is_readable(tmp_path):
    db = tmp_path / "legacy_schema.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE stock_prices (ticker TEXT, date TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL)")
    conn.execute("INSERT INTO stock_prices VALUES ('2330','2026-10-13',100,105,99,103,1000)")
    conn.commit()
    try:
        records = DataMaintenanceEngine._select_price_rows_with_optional_flags(conn)
    finally:
        conn.close()
    assert len(records) == 1
    assert records[0]["ticker"] == "2330"
    assert records[0]["is_intraday_estimate"] == 0


def test_list_quarantine_handles_database_without_quarantine_table(tmp_path):
    db = tmp_path / "no_quarantine.db"
    sqlite3.connect(db).close()
    result = DataMaintenanceEngine.list_quarantine(str(db))
    assert result["exists"] is True
    assert result["rows"] == []
    assert result["state_counts"] == {}
    assert result["message"] == "尚未建立隔離表"
