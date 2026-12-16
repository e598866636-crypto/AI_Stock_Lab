# -*- coding: utf-8 -*-
"""
tests/test_stock_directory_engine.py

用合成資料驗證 StockDirectoryEngine._is_etf_heuristic()（不連網路）。
背景：舊邏輯只靠「產業別」文字判斷，實測發現 TWSE ISIN 頁面對 ETF 從不
填產業別，導致 0050 這種真實 ETF 被誤判為 False——這裡直接針對真實觀察到
的案例寫回歸測試，避免同樣的錯誤再犯一次。
"""
import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from engines.stock_directory_engine import StockDirectoryEngine


def test_0050_detected_as_etf_with_empty_industry():
    # 真實觀察到的案例：industry 是 str(NaN) 轉出來的 "nan"
    assert StockDirectoryEngine._is_etf_heuristic("0050", "元大台灣50", "nan") is True
    print("✅ test_0050_detected_as_etf_with_empty_industry 通過")


def test_006208_detected_as_etf():
    assert StockDirectoryEngine._is_etf_heuristic("006208", "富邦台50", "") is True
    print("✅ test_006208_detected_as_etf 通過")


def test_leveraged_etf_00631l_detected():
    assert StockDirectoryEngine._is_etf_heuristic("00631L", "元大台灣50正2", "") is True
    print("✅ test_leveraged_etf_00631l_detected 通過")


def test_ordinary_stock_not_flagged_as_etf():
    assert StockDirectoryEngine._is_etf_heuristic("2330", "台積電", "半導體業") is False
    print("✅ test_ordinary_stock_not_flagged_as_etf 通過")


def test_non_00_prefixed_etf_still_caught_via_industry_text():
    # 邊緣案例：如果不巧有非 00 開頭、但產業別確實標了 ETF 字樣的情況，
    # 輔助條件仍要能接住，不完全依賴代碼前綴這單一訊號
    assert StockDirectoryEngine._is_etf_heuristic("9999", "某商品", "ETF受益憑證") is True
    print("✅ test_non_00_prefixed_etf_still_caught_via_industry_text 通過")


def test_industry_nan_string_not_treated_as_real_content():
    # "nan" 字串本身不該被誤判成任何有意義的產業別內容
    assert StockDirectoryEngine._is_etf_heuristic("2454", "聯發科", "nan") is False
    print("✅ test_industry_nan_string_not_treated_as_real_content 通過")


if __name__ == "__main__":
    test_0050_detected_as_etf_with_empty_industry()
    test_006208_detected_as_etf()
    test_leveraged_etf_00631l_detected()
    test_ordinary_stock_not_flagged_as_etf()
    test_non_00_prefixed_etf_still_caught_via_industry_text()
    test_industry_nan_string_not_treated_as_real_content()
    print("\n🎉 全部 StockDirectoryEngine 測試通過")


def _market_frame(market, code):
    import pandas as pd
    return pd.DataFrame([{
        "code": code, "name": f"測試公司{code}", "market": market, "industry": "測試業",
        "is_etf": None, "yf_suffix": StockDirectoryEngine.SUFFIX_MAP[market],
        "etf_classification_status": "unknown", "etf_source": None,
        "etf_heuristic": StockDirectoryEngine._is_etf_heuristic(code, f"測試公司{code}", ""),
    }])


def test_market_parser_handles_official_combined_code_name_header():
    html = """<html><body><table>
    <tr><th>有價證券代號及名稱</th><th>國際證券辨識號碼(ISIN Code)</th><th>上市日</th><th>市場別</th><th>產業別</th><th>CFICode</th><th>備註</th></tr>
    <tr><td>2330　台積電</td><td>TW0002330008</td><td>1994/09/05</td><td>上市</td><td>半導體業</td><td>ESVUFR</td><td></td></tr>
    <tr><td>0050　元大台灣50</td><td>TW0000050004</td><td>2003/06/30</td><td>上市</td><td></td><td>CEOGEU</td><td></td></tr>
    </table></body></html>"""
    result = StockDirectoryEngine._extract_market_records(html, "listed")
    assert set(result["code"]) == {"2330", "0050"}
    etf_row = result[result["code"] == "0050"].iloc[0]
    assert etf_row["is_etf"] is None or str(etf_row["is_etf"]) == "None"
    assert bool(etf_row["etf_heuristic"]) is True
    assert etf_row["etf_classification_status"] == "unknown"


def test_official_security_master_parser_distinguishes_etf_stock_and_unknown(monkeypatch):
    html = """<html><body><table>
    <tr><th>Page No.</th><th>ISIN Code</th><th>Security Code</th><th>Security Name</th><th>Market</th><th>Type of security</th><th>Industrial Group</th><th>Date Stock Listed</th><th>CFICode</th><th>Remarks</th></tr>
    <tr><td>1</td><td>TW0000050004</td><td>0050</td><td>元大台灣50</td><td>Taiwan Stock Exchange</td><td>ETF</td><td></td><td>2003</td><td>CEOGEU</td><td></td></tr>
    <tr><td>1</td><td>TW0002330008</td><td>2330</td><td>台積電</td><td>Taiwan Stock Exchange</td><td>Stock</td><td>Semiconductor</td><td>1994</td><td>ESVUFR</td><td></td></tr>
    <tr><td>1</td><td>TW0009999999</td><td>9999</td><td>測試未知型別</td><td>Taiwan Stock Exchange</td><td>Other instrument</td><td></td><td></td><td></td><td></td></tr>
    </table></body></html>"""
    monkeypatch.setattr(StockDirectoryEngine, "_request_text", classmethod(lambda cls, url, timeout=25: html))
    result = StockDirectoryEngine.fetch_official_security_types()
    assert result["0050"]["is_etf"] is True
    assert result["2330"]["is_etf"] is False
    assert result["9999"]["is_etf"] is None


def test_refresh_saves_names_if_official_etf_type_source_fails(tmp_path, monkeypatch):
    from engines.db_engine import DatabaseEngine
    from engines.stock_directory_engine import StockDirectoryEngine

    db = tmp_path / "directory.db"
    monkeypatch.setattr(StockDirectoryEngine, "MIN_EXPECTED_ROWS", {"listed": 1, "otc": 1, "emerging": 1})
    mapping = {"listed": _market_frame("listed", "2330"),
               "otc": _market_frame("otc", "6488"),
               "emerging": _market_frame("emerging", "7777")}
    monkeypatch.setattr(StockDirectoryEngine, "fetch_market_list", classmethod(lambda cls, market: mapping[market]))
    monkeypatch.setattr(StockDirectoryEngine, "fetch_official_security_types",
                        classmethod(lambda cls: (_ for _ in ()).throw(RuntimeError("fixture unavailable"))))

    result = StockDirectoryEngine.refresh_all(db_path=str(db))
    directory = DatabaseEngine.load_stock_directory(db_path=str(db))
    sync = DatabaseEngine.load_data_source_sync(db_path=str(db)).set_index("source_key")
    assert result["status"] == "degraded"
    assert len(directory) == 3
    assert directory["is_etf"].isna().all()
    assert set(directory["etf_classification_status"]) == {"unknown"}
    assert sync.loc["stock_directory", "status"] == "ok"
    assert sync.loc["stock_directory_etf_types", "status"] == "error"


def test_refresh_failure_preserves_previous_directory(tmp_path, monkeypatch):
    import pandas as pd
    from engines.db_engine import DatabaseEngine

    db = tmp_path / "directory.db"
    DatabaseEngine.replace_stock_directory_all(pd.DataFrame([{
        "code": "1234", "market": "listed", "name": "舊名錄保留", "industry": "測試",
        "is_etf": None, "yf_suffix": ".TW", "etf_classification_status": "unknown",
        "etf_source": None, "etf_heuristic": None,
    }]), db_path=str(db))
    monkeypatch.setattr(StockDirectoryEngine, "MIN_EXPECTED_ROWS", {"listed": 1, "otc": 1, "emerging": 1})
    def fetch(cls, market):
        if market == "otc":
            raise RuntimeError("synthetic network failure")
        return _market_frame(market, {"listed": "2330", "emerging": "7777"}[market])
    monkeypatch.setattr(StockDirectoryEngine, "fetch_market_list", classmethod(fetch))
    result = StockDirectoryEngine.refresh_all(db_path=str(db))
    directory = DatabaseEngine.load_stock_directory(db_path=str(db))
    assert result["status"] == "error"
    assert result["cache_preserved"] is True
    assert list(directory["code"]) == ["1234"]
