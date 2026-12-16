import sqlite3
import pandas as pd

from engines.chip_engine import ChipEngine
from engines.db_engine import DatabaseEngine


def test_tdcc_snapshot_persists_latest_valid_rows_and_idempotently_upserts(tmp_path):
    db = tmp_path / "tdcc.db"
    df = pd.DataFrame([
        {"資料日期": "1151009", "證券代號": "0050", "持股分級": "15", "人數": "800", "股數": "150000000", "占集保庫存數比例%": "45.5"},
        {"資料日期": "1151009", "證券代號": "0050", "持股分級": "17", "人數": "100000", "股數": "300000000", "占集保庫存數比例%": "100"},
        {"資料日期": "1151009", "證券代號": "2330", "持股分級": "15", "人數": "1200", "股數": "900000000", "占集保庫存數比例%": "38.1"},
        {"資料日期": "1151009", "證券代號": "2330", "持股分級": "17", "人數": "200000", "股數": "25000000000", "占集保庫存數比例%": "100"},
    ])
    result = ChipEngine._persist_shareholding_snapshot_history(df, db_path=str(db))
    assert result["rows_saved"] == 2
    assert result["latest_date"] == "2026-10-09"
    result2 = ChipEngine._persist_shareholding_snapshot_history(df, db_path=str(db))
    assert result2["rows_saved"] == 2
    conn = sqlite3.connect(db)
    try:
        rows = conn.execute("SELECT date,code,large_holder_pct FROM shareholding_snapshot_history ORDER BY code").fetchall()
        metadata = conn.execute("SELECT status,source_data_date,record_count FROM data_source_sync WHERE source_key='tdcc_shareholding'").fetchone()
    finally:
        conn.close()
    assert rows == [("2026-10-09", "0050", 45.5), ("2026-10-09", "2330", 38.1)]
    assert metadata == ("ok", "2026-10-09", 2)


def test_invalid_shareholding_snapshot_date_or_pct_is_not_saved(tmp_path):
    db = tmp_path / "tdcc.db"
    DatabaseEngine.get_connection(str(db)).close()
    # All invalid rows are rejected and an exception is explicit, never a fake zero baseline.
    try:
        DatabaseEngine.save_shareholding_snapshots_bulk([
            {"date": "2026-13-40", "code": "2330", "large_holder_pct": 45},
            {"date": "2026-10-09", "code": "0050", "large_holder_pct": 150},
        ], db_path=str(db))
    except ValueError as exc:
        assert "沒有可寫入" in str(exc)
    else:
        raise AssertionError("invalid shareholding snapshot values must be rejected")
