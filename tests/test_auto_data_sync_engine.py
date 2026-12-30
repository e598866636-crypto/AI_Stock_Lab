import sqlite3
from datetime import date

import pandas as pd
import pytest

from engines.db_engine import DatabaseEngine
from engines.auto_data_sync_engine import AutoDataSyncEngine


class FakeYFinance:
    def __init__(self, empty_for=None):
        self.calls = []
        self.empty_for = set(empty_for or [])

    def download(self, tickers, **kwargs):
        symbols = tickers.split() if isinstance(tickers, str) else list(tickers)
        self.calls.append((symbols, kwargs))
        if all(symbol in self.empty_for for symbol in symbols):
            return pd.DataFrame()
        index = pd.to_datetime(["2025-01-02", "2025-01-03"])
        columns = pd.MultiIndex.from_product([symbols, ["Open", "High", "Low", "Close", "Volume"]])
        data = []
        for _ in index:
            row = []
            for symbol in symbols:
                if symbol in self.empty_for:
                    row.extend([None] * 5)
                else:
                    row.extend([100.0, 105.0, 98.0, 102.0, 1000.0])
            data.append(row)
        return pd.DataFrame(data, index=index, columns=columns)


def _add_directory(db_path):
    DatabaseEngine.replace_stock_directory_all(pd.DataFrame([
        {"code": "2330", "market": "listed", "name": "台積電", "industry": "半導體業", "is_etf": None, "yf_suffix": ".TW"},
        {"code": "2317", "market": "listed", "name": "鴻海", "industry": "其他電子業", "is_etf": None, "yf_suffix": ".TW"},
        {"code": "6488", "market": "otc", "name": "環球晶", "industry": "半導體業", "is_etf": None, "yf_suffix": ".TWO"},
    ]), db_path=str(db_path), source_data_date="2026-10-14")


def test_symbol_columns_handles_ticker_first_multiindex(monkeypatch):
    fake = FakeYFinance()
    monkeypatch.setattr("engines.auto_data_sync_engine.yf", fake)
    raw = fake.download("2330.TW 2317.TW")
    frame = AutoDataSyncEngine._symbol_columns(raw, "2330.TW", 2)
    assert list(frame.columns) == ["date", "open", "high", "low", "close", "volume", "is_intraday_estimate"]
    assert len(frame) == 2
    assert frame.iloc[0]["close"] == 102.0
    assert frame["is_intraday_estimate"].eq(False).all()


def test_sync_price_universe_downloads_batched_and_persists_canonical_tickers(tmp_path, monkeypatch):
    db = tmp_path / "auto.db"
    _add_directory(db)
    fake = FakeYFinance()
    monkeypatch.setattr("engines.auto_data_sync_engine.yf", fake)
    result = AutoDataSyncEngine.sync_price_universe(
        universe="directory", max_tickers=3, batch_size=2, db_path=str(db))
    assert result["status"] == "ok"
    assert result["selected"] == 3
    assert result["updated"] == 3
    assert len(fake.calls) == 2
    conn = sqlite3.connect(db)
    try:
        tickers = {r[0] for r in conn.execute("SELECT DISTINCT ticker FROM stock_prices")}
        assert tickers == {"2330", "2317", "6488"}
        rows = conn.execute("SELECT COUNT(*) FROM stock_prices").fetchone()[0]
        assert rows == 6
        sync = conn.execute("SELECT status FROM data_source_sync WHERE source_key='auto_stock_prices'").fetchone()[0]
        assert sync == "ok"
    finally:
        conn.close()


def test_sync_universe_rotation_does_not_always_select_first_batch(tmp_path, monkeypatch):
    db = tmp_path / "rot.db"
    _add_directory(db)
    fake = FakeYFinance()
    monkeypatch.setattr("engines.auto_data_sync_engine.yf", fake)
    first = AutoDataSyncEngine.sync_price_universe("directory", 1, 1, str(db))
    second = AutoDataSyncEngine.sync_price_universe("directory", 1, 1, str(db))
    assert first["selected"] == second["selected"] == 1
    assert first["rotation"]["cursor_start"] != second["rotation"]["cursor_start"]


def test_missing_yfinance_fails_with_actionable_error(monkeypatch):
    monkeypatch.setattr("engines.auto_data_sync_engine.yf", None)
    with pytest.raises(ImportError, match="yfinance"):
        AutoDataSyncEngine._download(["2330.TW"])


def test_auto_sync_dry_run_does_not_fetch_network_or_change_prices(tmp_path, monkeypatch):
    db = tmp_path / "dry.db"
    _add_directory(db)
    fake = FakeYFinance()
    monkeypatch.setattr("engines.auto_data_sync_engine.yf", fake)
    result = AutoDataSyncEngine.run(profile="custom", trigger_type="test", db_path=str(db),
                                   project_root=str(tmp_path), universe="directory", max_tickers=2,
                                   dry_run=True, refresh_directory=False, update_prices=True,
                                   update_benchmark=True, sync_shareholding=True, backfill_events=True)
    assert result["dry_run"] is True
    assert fake.calls == []
    conn = sqlite3.connect(db)
    try:
        assert conn.execute("SELECT COUNT(*) FROM stock_prices").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM auto_sync_runs").fetchone()[0] == 1
    finally:
        conn.close()


def test_auto_sync_lock_prevents_duplicate_runs(tmp_path):
    db = tmp_path / "lock.db"
    owner1, owner2 = "process-1", "process-2"
    assert AutoDataSyncEngine._acquire_lock(owner1, str(db)) is True
    try:
        assert AutoDataSyncEngine._acquire_lock(owner2, str(db)) is False
    finally:
        AutoDataSyncEngine._release_lock(owner1, str(db))
    assert AutoDataSyncEngine._acquire_lock(owner2, str(db)) is True
    AutoDataSyncEngine._release_lock(owner2, str(db))


def test_invalid_ohlcv_source_rows_are_not_saved(tmp_path, monkeypatch):
    db = tmp_path / "bad.db"
    _add_directory(db)

    class BadFrameYF:
        def download(self, tickers, **kwargs):
            symbols = tickers.split()
            idx = pd.to_datetime(["2025-01-02", "2025-01-03"])
            columns = pd.MultiIndex.from_product([symbols, ["Open", "High", "Low", "Close", "Volume"]])
            data = []
            for i in range(2):
                row = []
                for _symbol in symbols:
                    row.extend([100, 90 if i == 1 else 105, 98, 100, -1 if i == 1 else 1000])
                data.append(row)
            return pd.DataFrame(data, index=idx, columns=columns)

    monkeypatch.setattr("engines.auto_data_sync_engine.yf", BadFrameYF())
    result = AutoDataSyncEngine.sync_price_universe("directory", 1, 1, str(db))
    assert result["updated"] == 1
    assert result["invalid_source_rows"] == 1
    # v2.11.0：無效列已排除未保存、全數更新成功 → ok＋警告另列
    assert result["status"] == "ok"
    assert result["warnings"]
    conn = sqlite3.connect(db)
    try:
        assert conn.execute("SELECT COUNT(*) FROM stock_prices").fetchone()[0] == 1
        assert conn.execute("SELECT MIN(date), MAX(date) FROM stock_prices").fetchone() == ("2025-01-02", "2025-01-02")
    finally:
        conn.close()


def test_macro_snapshot_records_success_and_uses_actual_source_date(tmp_path, monkeypatch):
    from engines.macro_engine import MacroEngine
    db = tmp_path / "macro.db"
    snapshot = {
        name: {"status": "ok", "symbol": symbol, "source_data_date": "2026-10-14", "latest": 1.0}
        for name, symbol in MacroEngine.TICKERS.items()
    }
    called = {}
    def fake_snapshot(**kwargs):
        called.update(kwargs)
        return snapshot
    monkeypatch.setattr(MacroEngine, "get_snapshot", staticmethod(fake_snapshot))
    result = AutoDataSyncEngine._sync_macro_snapshot(str(db), force=True)
    assert result["status"] == "ok"
    assert result["success_count"] == len(MacroEngine.TICKERS)
    assert result["latest_source_date"] == "2026-10-14"
    assert called["db_path"] == str(db)
    assert called["force_refresh"] is True
    conn = sqlite3.connect(db)
    try:
        row = conn.execute("SELECT status, source_data_date FROM data_source_sync WHERE source_key='macro_snapshot'").fetchone()
        assert row == ("ok", "2026-10-14")
    finally:
        conn.close()


def test_macro_partial_failure_is_not_marked_success(tmp_path, monkeypatch):
    from engines.macro_engine import MacroEngine
    db = tmp_path / "macro_partial.db"
    names = list(MacroEngine.TICKERS.items())
    snapshot = {name: {"status": "ok", "source_data_date": "2026-10-14", "latest": 1.0} for name, _ in names[:-1]}
    snapshot[names[-1][0]] = {"status": "unavailable", "message": "network down"}
    monkeypatch.setattr(MacroEngine, "get_snapshot", staticmethod(lambda **kwargs: snapshot))
    result = AutoDataSyncEngine._sync_macro_snapshot(str(db), force=True)
    assert result["status"] == "degraded"
    conn = sqlite3.connect(db)
    try:
        assert conn.execute("SELECT status, last_success_at FROM data_source_sync WHERE source_key='macro_snapshot'").fetchone() == ("degraded", None)
    finally:
        conn.close()


def test_watchlist_news_sync_uses_custom_db_and_respects_refresh_cooldown(tmp_path, monkeypatch):
    from engines.news_engine import NewsEngine
    db = tmp_path / "news.db"
    _add_directory(db)
    DatabaseEngine.set_watchlist_status("2330", "觀察中", db_path=str(db))
    calls = []
    def fake_news(code, **kwargs):
        calls.append((code, kwargs))
        return {"status": "ok", "items": [{"title": "測試新聞"}], "summary_stats": {"total": 1}}
    monkeypatch.setattr(NewsEngine, "get_news_with_sentiment", staticmethod(fake_news))
    first = AutoDataSyncEngine._sync_watchlist_news(str(db), force=False, max_tickers=10)
    second = AutoDataSyncEngine._sync_watchlist_news(str(db), force=False, max_tickers=10)
    assert first["status"] == "ok"
    assert first["fetched"] == 1
    assert second["status"] == "skipped"
    assert len(calls) == 1
    assert calls[0][1]["db_path"] == str(db)
    assert calls[0][1]["force_refresh"] is True
    conn = sqlite3.connect(db)
    try:
        assert conn.execute("SELECT status, record_count FROM data_source_sync WHERE source_key='watchlist_news'").fetchone() == ("ok", 1)
    finally:
        conn.close()


def test_directory_sync_prioritizes_watchlist_within_daily_quota(tmp_path, monkeypatch):
    db = tmp_path / "priority.db"
    _add_directory(db)
    DatabaseEngine.set_watchlist_status("2330", "觀察中", db_path=str(db))
    fake = FakeYFinance()
    monkeypatch.setattr("engines.auto_data_sync_engine.yf", fake)
    result = AutoDataSyncEngine.sync_price_universe("directory", max_tickers=3, batch_size=3, db_path=str(db))
    assert result["priority_selected"] == 1
    conn = sqlite3.connect(db)
    try:
        saved_tickers = {row[0] for row in conn.execute("SELECT DISTINCT ticker FROM stock_prices")}
    finally:
        conn.close()
    assert "2330" in saved_tickers
    assert len(saved_tickers) == 3


def test_recent_failed_source_is_due_for_retry_even_with_older_success(tmp_path):
    db = tmp_path / "retry.db"
    DatabaseEngine.record_data_source_sync("macro_snapshot", "ok", record_count=10,
                                           source_data_date="2026-10-14", db_path=str(db))
    DatabaseEngine.record_data_source_sync("macro_snapshot", "error", message="temporary failure", db_path=str(db))
    assert AutoDataSyncEngine._is_due("macro_snapshot", __import__("datetime").timedelta(hours=6), str(db)) is True


def test_stale_ticker_is_selected_before_fresh_tickers_outside_rotation_window(tmp_path, monkeypatch):
    db = tmp_path / "stale_first.db"
    _add_directory(db)
    today = AutoDataSyncEngine._now().date()
    from engines.auto_update import expected_latest_trading_day
    fresh_date = expected_latest_trading_day().isoformat()
    stale_date = "2025-01-03"
    for ticker, symbol, last_date, price in [
        ("2317", "2317.TW", fresh_date, 100.0),
        ("2330", "2330.TW", fresh_date, 200.0),
        ("6488", "6488.TWO", stale_date, 300.0),
    ]:
        DatabaseEngine.save_prices(ticker, pd.DataFrame([{
            "date": last_date, "open": price, "high": price + 1, "low": price - 1,
            "close": price, "volume": 1000, "is_intraday_estimate": False,
        }]), resolved_symbol=symbol, db_path=str(db))
    fake = FakeYFinance()
    monkeypatch.setattr("engines.auto_data_sync_engine.yf", fake)
    result = AutoDataSyncEngine.sync_price_universe(
        universe="cached", max_tickers=1, batch_size=1, db_path=str(db), request_pause_seconds=0)
    assert result["status"] == "ok"
    assert result["selected_tickers"] == ["6488"]
    assert result["stale_selected"] == 1
    assert fake.calls[0][0] == ["6488.TWO"]


def test_failed_shareholding_fetch_records_error_for_next_run_retry(tmp_path, monkeypatch):
    from engines.chip_engine import ChipEngine
    db = tmp_path / "shareholding_retry.db"
    monkeypatch.setattr(ChipEngine, "_fetch_shareholding_distribution_full", staticmethod(lambda **kwargs: pd.DataFrame()))
    monkeypatch.setattr(ChipEngine, "_last_fetch_error", {"shareholding": "temporary network failure"}, raising=False)
    result = AutoDataSyncEngine._sync_shareholding(str(db), force=True)
    assert result["status"] == "error"
    assert AutoDataSyncEngine._is_due("tdcc_shareholding", __import__("datetime").timedelta(days=6), str(db)) is True


def test_directory_classification_error_retries_even_when_market_directory_is_fresh(tmp_path, monkeypatch):
    from engines.stock_directory_engine import StockDirectoryEngine
    db = tmp_path / "directory_type_retry.db"
    _add_directory(db)
    DatabaseEngine.record_data_source_sync("stock_directory", "ok", record_count=3,
        source_data_date=AutoDataSyncEngine._now().date().isoformat(), db_path=str(db))
    DatabaseEngine.record_data_source_sync("stock_directory_etf_types", "error", message="source unavailable", db_path=str(db))
    called = []
    monkeypatch.setattr(StockDirectoryEngine, "refresh_all", classmethod(lambda cls, db_path=None: called.append(db_path) or {"status": "degraded"}))
    result = AutoDataSyncEngine._sync_directory(str(db), force=False)
    assert result["status"] == "degraded"
    assert called == [str(db)]


def test_scheduler_exit_code_surfaces_partial_source_failure():
    from research.auto_data_sync import exit_code_for_result
    assert exit_code_for_result({"status": "ok", "errors": []}) == 0
    assert exit_code_for_result({"status": "degraded", "errors": ["stock_prices"]}) == 2
    assert exit_code_for_result({"status": "error"}) == 1
    assert exit_code_for_result({"status": "busy"}) == 3
    assert exit_code_for_result({"status": "degraded", "errors": ["x"]}, dry_run=True) == 0


def test_future_dated_price_is_selected_for_refresh():
    future = (AutoDataSyncEngine._now().date() + pd.Timedelta(days=1)).isoformat()
    item = {"ticker": "2330", "symbol": "2330.TW", "name": "台積電"}
    assert AutoDataSyncEngine._needs_refresh(item, {"2330": future}) is True


def test_symbol_columns_reports_disjoint_quality_counts_and_filters_future_rows():
    idx = pd.to_datetime([
        "2026-10-14", "2026-10-14", "2026-10-13", "2026-10-16", "2026-10-15"
    ])
    frame = pd.DataFrame({
        "Open": [100, 101, 100, 100, 100],
        "High": [105, 106, 90, 105, 105],
        "Low": [98, 99, 98, 98, 98],
        "Close": [102, 103, 100, 102, 102],
        "Volume": [1000, 1200, 1000, 1000, 1000],
    }, index=idx)
    result = AutoDataSyncEngine._symbol_columns(
        frame, "2330.TW", 1, now=__import__("datetime").datetime(2026, 10, 15, 12, 0)
    )
    stats = result.attrs["source_stats"]
    assert result["date"].tolist() == ["2026-10-14"]
    assert result.iloc[0]["close"] == 103
    assert stats["raw_rows"] == 5
    assert stats["invalid_ohlc_rows"] == 1
    assert stats["future_dated_rows"] == 1
    assert stats["duplicate_date_rows"] == 1
    assert stats["partial_current_day_rows"] == 1
    assert stats["invalid_source_rows"] == 2
    assert stats["rows_excluded_total"] == 4


def test_symbol_columns_rejects_infinite_numeric_values():
    idx = pd.to_datetime(["2026-10-14", "2026-10-13"])
    frame = pd.DataFrame({
        "Open": [100, float("inf")], "High": [105, float("inf")],
        "Low": [98, 98], "Close": [102, 100], "Volume": [1000, 500],
    }, index=idx)
    result = AutoDataSyncEngine._symbol_columns(
        frame, "2330.TW", 1, now=__import__("datetime").datetime(2026, 10, 15, 20, 0)
    )
    assert result["date"].tolist() == ["2026-10-14"]
    assert result.attrs["source_stats"]["missing_numeric_rows"] == 1


def test_missing_symbol_falls_back_to_single_download(tmp_path, monkeypatch):
    db = tmp_path / "fallback.db"
    _add_directory(db)

    class OneSymbolFallbackYF:
        def __init__(self):
            self.calls = []
        def download(self, tickers, **kwargs):
            self.calls.append(tickers)
            symbols = tickers.split()
            dates = pd.to_datetime(["2026-10-13", "2026-10-14"])
            if len(symbols) > 1:
                # Simulate Yahoo returning only the first symbol of a multi-symbol batch.
                columns = pd.MultiIndex.from_product([[symbols[0]], ["Open", "High", "Low", "Close", "Volume"]])
                return pd.DataFrame([[100, 105, 98, 102, 1000], [102, 106, 100, 104, 1100]], index=dates, columns=columns)
            return pd.DataFrame({"Open": [100, 102], "High": [105, 106], "Low": [98, 100],
                                 "Close": [102, 104], "Volume": [1000, 1100]}, index=dates)

    fake = OneSymbolFallbackYF()
    monkeypatch.setattr("engines.auto_data_sync_engine.yf", fake)
    result = AutoDataSyncEngine.sync_price_universe("directory", max_tickers=2, batch_size=2,
                                                    db_path=str(db), request_pause_seconds=0)
    assert result["single_symbol_fallback_attempts"] == 1
    assert result["single_symbol_fallback_recovered"] == 1
    assert result["updated"] == 2
    assert result["status"] == "ok"
    assert len(fake.calls) == 2


def test_source_health_separates_last_success_from_source_data_age(tmp_path):
    from datetime import datetime
    db = tmp_path / "health.db"
    _add_directory(db)
    DatabaseEngine.record_data_source_sync("auto_stock_prices", "ok", record_count=1,
        source_data_date="2026-10-01", db_path=str(db))
    health = AutoDataSyncEngine.get_pipeline_health(
        str(db), now=datetime(2026, 10, 15, 20, 0)
    )
    source = next(item for item in health["sources"] if item["source_key"] == "auto_stock_prices")
    assert source["status"] == "stale"
    assert source["source_data_date"] == "2026-10-01"
    assert source["last_success_at"] is not None
    assert "directory_count" in health["coverage"]


def test_pipeline_health_marks_empty_directory_blocked(tmp_path):
    from datetime import datetime
    db = tmp_path / "no_directory.db"
    health = AutoDataSyncEngine.get_pipeline_health(str(db), now=datetime(2026, 10, 15, 20, 0))
    directory = next(item for item in health["sources"] if item["source_key"] == "stock_directory")
    assert directory["status"] == "blocked"
    assert health["coverage"]["directory_count"] == 0


def test_yfinance_download_uses_adjustment_and_repair_flags(monkeypatch):
    class SpyYFinance:
        def __init__(self):
            self.kwargs = None
        def download(self, **kwargs):
            self.kwargs = kwargs
            return pd.DataFrame({"Open": [100], "High": [101], "Low": [99], "Close": [100], "Volume": [1000]},
                                index=pd.to_datetime(["2026-10-14"]))
    spy = SpyYFinance()
    monkeypatch.setattr("engines.auto_data_sync_engine.yf", spy)
    AutoDataSyncEngine._download(["2330.TW"], period="5d")
    assert spy.kwargs["auto_adjust"] is True
    assert spy.kwargs["repair"] is True
    assert spy.kwargs["interval"] == "1d"


def test_clean_single_symbol_retry_recovers_batch_corruption_without_final_degraded_status(tmp_path, monkeypatch):
    db = tmp_path / "recover_quality.db"
    _add_directory(db)

    class QualityFallbackYF:
        def __init__(self):
            self.calls = 0
        def download(self, tickers, **kwargs):
            self.calls += 1
            symbols = tickers.split()
            dates = pd.to_datetime(["2026-10-13", "2026-10-14"])
            if len(symbols) > 1:
                cols = pd.MultiIndex.from_product([[symbols[0]], ["Open", "High", "Low", "Close", "Volume"]])
                # First row is invalid OHLC, second row is valid.
                return pd.DataFrame([[100, 90, 98, 100, 1000], [101, 106, 100, 104, 1200]], index=dates, columns=cols)
            return pd.DataFrame({"Open": [100, 101], "High": [105, 106], "Low": [98, 100],
                                 "Close": [102, 104], "Volume": [1000, 1200]}, index=dates)

    fake = QualityFallbackYF()
    monkeypatch.setattr("engines.auto_data_sync_engine.yf", fake)
    result = AutoDataSyncEngine.sync_price_universe("directory", max_tickers=3, batch_size=3,
                                                    db_path=str(db), request_pause_seconds=0)
    assert result["single_symbol_fallback_attempts"] == 3
    assert result["single_symbol_fallback_recovered"] == 3
    assert result["batch_quality_counts"]["invalid_ohlc_rows"] == 1
    assert result["source_quality_counts"]["invalid_ohlc_rows"] == 0
    assert result["quality_recovered_by_fallback"] is True
    assert result["status"] == "ok"
    conn = sqlite3.connect(db)
    try:
        assert conn.execute("SELECT COUNT(*) FROM stock_prices").fetchone()[0] == 6
    finally:
        conn.close()


def test_price_sync_rejects_provider_latest_date_regression(tmp_path, monkeypatch):
    db = tmp_path / "price_date_regression.db"
    _add_directory(db)
    existing = pd.DataFrame({"date": ["2026-10-14"], "open": [100], "high": [105],
                             "low": [98], "close": [102], "volume": [1000]})
    DatabaseEngine.save_prices("2330", existing, resolved_symbol="2330.TW", db_path=str(db))

    class OlderProvider:
        def download(self, tickers, **kwargs):
            return pd.DataFrame({"Open": [97, 98], "High": [100, 101], "Low": [95, 96],
                                 "Close": [99, 100], "Volume": [900, 950]},
                                index=pd.to_datetime(["2026-10-12", "2026-10-13"]))

    monkeypatch.setattr("engines.auto_data_sync_engine.yf", OlderProvider())
    result = AutoDataSyncEngine.sync_price_universe("cached", max_tickers=1, batch_size=1,
                                                    db_path=str(db), request_pause_seconds=0)
    assert result["status"] == "error"
    assert result["updated"] == 0
    assert any("來源資料日期倒退" in item.get("error", "") for item in result["failed"])
    assert AutoDataSyncEngine._ticker_last_date("2330", str(db)) == "2026-10-14"


def test_benchmark_sync_rejects_provider_date_regression(tmp_path, monkeypatch):
    db = tmp_path / "benchmark_date_regression.db"
    existing = pd.DataFrame({"date": ["2026-10-14"], "open": [27000], "high": [27100],
                             "low": [26900], "close": [27050], "volume": [100000]})
    DatabaseEngine.save_prices("^TWII", existing, resolved_symbol="^TWII", db_path=str(db))

    class OlderBenchmarkProvider:
        def download(self, tickers, **kwargs):
            return pd.DataFrame({"Open": [26800, 26900], "High": [27000, 27050],
                                 "Low": [26700, 26800], "Close": [26950, 27000],
                                 "Volume": [100000, 110000]},
                                index=pd.to_datetime(["2026-10-12", "2026-10-13"]))

    monkeypatch.setattr("engines.auto_data_sync_engine.yf", OlderBenchmarkProvider())
    # v2.9.96：來源較舊拒絕覆寫屬正常保護，記 skipped_stale_source
    # 跳過而非同步失敗；chart 補列以 stub 隔離網路。
    monkeypatch.setattr(AutoDataSyncEngine, "_benchmark_chart_fallback",
                        classmethod(lambda cls, after: pd.DataFrame()))
    result = AutoDataSyncEngine.sync_benchmarks(db_path=str(db))
    assert result["status"] == "skipped_stale_source"
    assert "來源較舊" in result["message"]
    assert AutoDataSyncEngine._ticker_last_date("^TWII", str(db)) == "2026-10-14"
    sync = DatabaseEngine.load_data_source_sync(db_path=str(db)).set_index("source_key")
    assert sync.loc["auto_benchmark_prices", "status"] == "skipped_stale_source"


def test_missing_required_ohlcv_columns_are_counted_as_schema_issue():
    raw = pd.DataFrame({"Open": [100], "Close": [101]}, index=pd.to_datetime(["2026-10-14"]))
    result = AutoDataSyncEngine._symbol_columns(raw, "2330.TW", 1,
        now=__import__("datetime").datetime(2026, 10, 15, 20, 0))
    stats = result.attrs["source_stats"]
    assert result.empty
    assert stats["required_columns_missing"] == ["high", "low", "volume"]
    assert stats["required_columns_missing_responses"] == 1
    assert stats["required_columns_missing_rows"] == 1
    assert stats["invalid_source_rows"] == 1
    assert stats["rows_excluded_total"] == 1


def test_price_quality_status_uses_final_rows_not_recovered_batch_anomalies(tmp_path, monkeypatch):
    db = tmp_path / "fallback_quality_status.db"
    _add_directory(db)

    class CorruptThenCleanYF:
        def __init__(self):
            self.calls = 0
        def download(self, tickers, **kwargs):
            self.calls += 1
            symbols = tickers.split()
            dates = pd.to_datetime(["2026-10-13", "2026-10-14"])
            if len(symbols) > 1:
                cols = pd.MultiIndex.from_product([[symbols[0]], ["Open", "High", "Low", "Close", "Volume"]])
                return pd.DataFrame([[100, 90, 98, 100, 1000], [101, 106, 100, 104, 1200]], index=dates, columns=cols)
            return pd.DataFrame({"Open": [100, 101], "High": [105, 106], "Low": [98, 100],
                                 "Close": [102, 104], "Volume": [1000, 1200]}, index=dates)

    provider = CorruptThenCleanYF()
    monkeypatch.setattr("engines.auto_data_sync_engine.yf", provider)
    result = AutoDataSyncEngine.sync_price_universe("directory", 3, 3, str(db), request_pause_seconds=0)
    assert result["status"] == "ok"
    assert result["batch_quality_anomaly_rows"] > 0
    assert result["final_quality_anomaly_rows"] == 0
    assert result["quality_recovered_by_fallback"] is True
    assert provider.calls == 4


def test_pipeline_health_reports_future_and_invalid_stored_prices(tmp_path):
    from datetime import datetime
    db = tmp_path / "health_bad_prices.db"
    _add_directory(db)
    conn = DatabaseEngine.get_connection(str(db))
    try:
        conn.execute("INSERT INTO stock_prices(ticker,date,open,high,low,close,volume,is_intraday_estimate) VALUES(?,?,?,?,?,?,?,?)",
                     ("2330", "2026-10-14", 100, 90, 98, 100, 1000, 0))
        conn.execute("INSERT INTO stock_prices(ticker,date,open,high,low,close,volume,is_intraday_estimate) VALUES(?,?,?,?,?,?,?,?)",
                     ("2330", "2026-10-20", 100, 105, 98, 102, 1000, 0))
        conn.execute("INSERT INTO stock_prices(ticker,date,open,high,low,close,volume,is_intraday_estimate) VALUES(?,?,?,?,?,?,?,?)",
                     ("2317", "not-a-date", 100, 105, 98, 102, 1000, 1))
        conn.commit()
    finally:
        conn.close()
    DatabaseEngine.record_data_source_sync("auto_stock_prices", "ok", record_count=1,
        source_data_date="2026-10-14", db_path=str(db))
    health = AutoDataSyncEngine.get_pipeline_health(str(db), now=datetime(2026, 10, 15, 20, 0))
    coverage = health["coverage"]
    assert coverage["price_future_rows"] == 1
    assert coverage["price_future_ticker_count"] == 1
    assert coverage["price_invalid_date_rows"] == 1
    assert coverage["price_intraday_estimate_rows"] == 1
    assert coverage["price_invalid_ohlcv_rows"] == 1
    item = next(s for s in health["sources"] if s["source_key"] == "auto_stock_prices")
    assert item["status"] == "degraded"
    assert "未來日期" in item["recommended_action"]



def test_pipeline_health_survives_legacy_stock_price_schema(tmp_path):
    from datetime import datetime
    db = tmp_path / "legacy_price_schema.db"
    conn = sqlite3.connect(db)
    try:
        conn.execute("CREATE TABLE stock_prices (ticker TEXT, date TEXT)")
        conn.commit()
    finally:
        conn.close()
    health = AutoDataSyncEngine.get_pipeline_health(str(db), now=datetime(2026, 10, 15, 20, 0))
    assert health["coverage"]["price_schema_missing_columns"]
    item = next(s for s in health["sources"] if s["source_key"] == "auto_stock_prices")
    assert item["status"] == "degraded"
    assert "行情表缺必要欄位" in item["recommended_action"]



def test_pipeline_health_converts_aware_timestamp_to_taipei_date(tmp_path):
    from datetime import datetime, timezone
    db = tmp_path / "timezone_health.db"
    conn = DatabaseEngine.get_connection(str(db))
    try:
        conn.execute("INSERT INTO stock_prices(ticker,date,open,high,low,close,volume,is_intraday_estimate) VALUES(?,?,?,?,?,?,?,?)",
                     ("2330", "2026-10-15", 100, 105, 98, 102, 1000, 0))
        conn.commit()
    finally:
        conn.close()
    # 18:00 UTC on 14 Oct is 02:00 on 15 Oct in Taipei; this row is not future-dated.
    health = AutoDataSyncEngine.get_pipeline_health(str(db), now=datetime(2026, 10, 14, 18, 0, tzinfo=timezone.utc))
    assert health["coverage"]["price_future_rows"] == 0
    assert health["coverage"]["price_invalid_date_rows"] == 0
