"""v2.9.21 回歸測試：行情下載備援、重試與錯誤原因揭露（不連外網，全部用假 yfinance）。"""
import itertools
import logging
import types

import numpy as np
import pandas as pd
import pytest

import engines.data_engine as de
from engines.data_engine import DataEngine


def _make_df(n=30):
    idx = pd.date_range("2026-08-01", periods=n, freq="B", name="Date")
    base = np.linspace(100, 110, n)
    df = pd.DataFrame({"Open": base, "High": base + 1, "Low": base - 1,
                       "Close": base + 0.5, "Volume": np.full(n, 1000)}, index=idx)
    df.columns = pd.MultiIndex.from_product([df.columns, ["X"]])  # yfinance 1.x 單檔也是 MultiIndex
    return df


class _FakeShared:
    """模擬真實 yfinance 1.x：錯誤不會丟例外，而是寫進名為 'yfinance' 的 logger。"""
    def __init__(self):
        self._ERRORS = self

    def __setitem__(self, sym, msg):
        logging.getLogger("yfinance").error("['%s']: %s", sym, msg)


def _install_fake_yf(monkeypatch, download, history=None, errors=None):
    shared = _FakeShared()
    ticker = lambda sym: types.SimpleNamespace(
        history=(lambda **kw: history(sym)) if history else (lambda **kw: pd.DataFrame()),
        fast_info=types.SimpleNamespace(last_price=None))
    monkeypatch.setattr(de, "yf", types.SimpleNamespace(
        download=lambda sym, **kw: download(sym, kw, shared), Ticker=ticker, shared=shared))
    monkeypatch.setattr(de.time, "sleep", lambda s: None)


def test_retries_after_rate_limit_then_succeeds(monkeypatch):
    counter = itertools.count()
    def download(sym, kw, shared):
        if next(counter) < 2:
            raise Exception("YFRateLimitError('Too Many Requests')")
        return _make_df()
    _install_fake_yf(monkeypatch, download)
    df = DataEngine.get_stock_data("2330", use_cache=False)
    assert len(df) == 30 and {"date", "open", "high", "low", "close", "volume"} <= set(df.columns)


def test_falls_back_to_repair_false_when_repair_breaks(monkeypatch):
    seen = []
    def download(sym, kw, shared):
        seen.append(kw["repair"])
        if kw["repair"]:
            raise ValueError("repair internal error")
        return _make_df()
    _install_fake_yf(monkeypatch, download)
    assert len(DataEngine.get_stock_data("2330", use_cache=False, repair=True)) == 30
    assert seen[:2] == [True, False]


def test_default_scan_path_does_not_request_repair(monkeypatch):
    seen = []
    def download(sym, kw, shared):
        seen.append(kw["repair"])
        return _make_df()
    _install_fake_yf(monkeypatch, download)
    DataEngine.get_stock_data("2330", use_cache=False)
    assert seen == [False]


def test_otc_stock_falls_through_to_two_suffix(monkeypatch):
    def download(sym, kw, shared):
        return _make_df() if sym.endswith(".TWO") else pd.DataFrame()
    _install_fake_yf(monkeypatch, download)
    assert len(DataEngine.get_stock_data("6488", use_cache=False)) == 30


def test_ticker_history_fallback_when_download_is_dead(monkeypatch):
    def download(sym, kw, shared):
        raise ConnectionError("download path broken")
    def history(sym):
        d = _make_df(); d.columns = d.columns.get_level_values(0)
        d["Dividends"] = 0.0; d["Stock Splits"] = 0.0
        return d
    _install_fake_yf(monkeypatch, download, history)
    df = DataEngine.get_stock_data("2330", use_cache=False)
    assert "dividends" not in df.columns and len(df) == 30


def test_swallowed_rate_limit_is_reported_not_called_not_found(monkeypatch):
    """yfinance 真實行為：被限流時不丟例外，只回傳空表並寫入 shared._ERRORS。"""
    def download(sym, kw, shared):
        shared._ERRORS[sym] = "YFRateLimitError('Too Many Requests. Rate limited.')"
        return pd.DataFrame()
    _install_fake_yf(monkeypatch, download)
    with pytest.raises(Exception) as ei:
        DataEngine.get_stock_data("2330", use_cache=False)
    assert "速率限制" in str(ei.value) and "查無股票代碼" not in str(ei.value)


def test_genuinely_empty_still_reports_not_found(monkeypatch):
    _install_fake_yf(monkeypatch, lambda sym, kw, shared: pd.DataFrame())
    with pytest.raises(Exception) as ei:
        DataEngine.get_stock_data("9999", use_cache=False)
    assert "查無股票代碼" in str(ei.value)


def test_network_failure_surfaces_real_exception(monkeypatch):
    def download(sym, kw, shared):
        raise ConnectionError("Failed to resolve query1.finance.yahoo.com")
    _install_fake_yf(monkeypatch, download)
    with pytest.raises(Exception) as ei:
        DataEngine.get_stock_data("2330", use_cache=False)
    assert "ConnectionError" in str(ei.value) and "query1.finance.yahoo.com" in str(ei.value)


# ---- 批次同步路徑（AutoDataSyncEngine._download）----
def _install_fake_sync_yf(monkeypatch, download, errors=None):
    import engines.auto_data_sync_engine as sync
    shared = _FakeShared()
    monkeypatch.setattr(sync, "yf", types.SimpleNamespace(download=lambda **kw: download(kw, shared), shared=shared))
    monkeypatch.setattr(sync.time, "sleep", lambda s: None)
    return sync.AutoDataSyncEngine


def test_sync_download_falls_back_to_repair_false(monkeypatch):
    seen = []
    def download(kw, shared):
        seen.append(kw["repair"])
        if kw["repair"]:
            raise ValueError("repair internal error")
        return _make_df()
    eng = _install_fake_sync_yf(monkeypatch, download)
    assert not eng._download(["2330.TW"], period="5d").empty
    assert seen[:2] == [True, False]


def test_sync_download_backs_off_on_rate_limit_and_recovers(monkeypatch):
    counter = itertools.count()
    def download(kw, shared):
        if next(counter) < 2:
            shared._ERRORS["2330.TW"] = "YFRateLimitError('Too Many Requests')"
            return pd.DataFrame()
        return _make_df()
    eng = _install_fake_sync_yf(monkeypatch, download)
    assert not eng._download(["2330.TW"], period="5d").empty


def test_sync_download_reports_real_cause(monkeypatch):
    def download(kw, shared):
        shared._ERRORS["2330.TW"] = "YFRateLimitError('Too Many Requests')"
        return pd.DataFrame()
    eng = _install_fake_sync_yf(monkeypatch, download)
    with pytest.raises(RuntimeError) as ei:
        eng._download(["2330.TW"], period="5d")
    assert "Too Many Requests" in str(ei.value)


def test_capture_ignores_not_found_but_keeps_real_errors():
    from engines.yf_error_capture import capture_yf_errors, hidden_error
    with capture_yf_errors() as cap:
        logging.getLogger("yfinance").error("$2330.TWO: possibly delisted; no price data found (period=2y)")
    assert hidden_error(cap) is None
    with capture_yf_errors() as cap:
        logging.getLogger("yfinance").error("Failed to get ticker 'X' reason: Could not resolve host")
    assert "resolve host" in str(hidden_error(cap))


def test_otc_miss_message_does_not_become_network_error(monkeypatch):
    """.TW 回「查無資料」的 logger 訊息不應被當成網路錯誤，.TWO 仍可成功。"""
    def download(sym, kw, shared):
        if sym.endswith(".TW"):
            logging.getLogger("yfinance").error("$%s: possibly delisted; no price data found", sym)
            return pd.DataFrame()
        return _make_df()
    _install_fake_yf(monkeypatch, download)
    assert len(DataEngine.get_stock_data("6488", use_cache=False)) == 30


def test_scan_aborts_early_after_consecutive_network_failures(monkeypatch):
    from engines.scanner_engine import ScannerEngine
    calls = []
    def boom(ticker, use_cache=True, max_age_hours=6, **kw):
        calls.append(ticker)
        raise Exception(f"【錯誤】下載 [{ticker}] 行情失敗：RuntimeError: Could not resolve host")
    monkeypatch.setattr(DataEngine, "get_stock_data", staticmethod(boom))
    result_df, error_df = ScannerEngine.scan(tickers=["1101", "1102", "1103", "1104", "1105"], use_cache=False)
    assert result_df.empty
    assert calls == ["1101", "1102", "1103"]            # 第 3 檔失敗後即停止，不再白等
    assert len(error_df) == 5                            # 其餘 2 檔仍列入失敗清單並註明已中止
    assert error_df["錯誤訊息"].str.contains("已中止").sum() == 2


def test_scan_streak_resets_when_a_ticker_succeeds_or_fails_for_other_reason(monkeypatch):
    from engines.scanner_engine import ScannerEngine
    calls = []
    def mixed(ticker, use_cache=True, max_age_hours=6, **kw):
        calls.append(ticker)
        if ticker == "1102":
            raise Exception("【錯誤】查無股票代碼 [1102] 的資料。")   # 非網路類，應重置連續計數
        raise Exception(f"【錯誤】下載 [{ticker}] 行情失敗：timeout")
    monkeypatch.setattr(DataEngine, "get_stock_data", staticmethod(mixed))
    ScannerEngine.scan(tickers=["1101", "1102", "1103", "1104", "1105"], use_cache=False)
    assert calls == ["1101", "1102", "1103", "1104", "1105"]
