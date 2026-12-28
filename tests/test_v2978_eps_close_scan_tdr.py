"""v2.9.78：EPS YTD/TTM 分離、收盤日期明示、條件篩選拆分、TDR 分類。"""
import math
import os
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("TQAI_DISABLE_OFFICIAL_FUNDAMENTALS", "1")
ROOT = Path(__file__).resolve().parent.parent
APP = (ROOT / "app.py").read_text(encoding="utf-8")

OFFICIAL_2330 = {
    "status": "ok", "pe_ratio": 21.58, "price_to_book": 7.86,
    "dividend_yield_pct": 1.04, "eps_basic_cumulative": 78.75,
    "eps_year": "115", "eps_season": "3",
    "revenue_yoy_pct": 10.0, "source": "TWSE/TPEx 官方 OpenAPI 快照",
}


def test_version_synced():
    assert 'APP_VERSION = "v2.9.82"' in APP
    assert "v2.9.82" in (ROOT / "VERSION.txt").read_text(encoding="utf-8")
    assert (ROOT / "CHANGELOG_v2.9.78.md").exists()


def test_official_only_snapshot_ytd_not_ttm():
    from engines.fundamental_engine import FundamentalEngine
    snap = FundamentalEngine._snapshot_from_official("2330", "2330", OFFICIAL_2330)
    assert math.isnan(snap["eps_ttm"])          # 累計不得冒充 TTM
    assert snap["eps_ytd"] == 78.75
    assert snap["eps_ytd_period"] == "115年第3季累計"
    assert snap["pe_ttm"] == 21.58
    assert "近四季" in snap["pe_denominator"] and "非" in snap["pe_denominator"]
    # PE 分母非 78.75：21.58×78.75 遠超股價量級，口徑分離可稽核
    assert snap["pe_ttm"] * snap["eps_ytd"] > 1000


def test_yfinance_eps_stays_ttm_and_ytd_separate():
    from engines.fundamental_engine import FundamentalEngine

    class _Tkr:
        info = {"trailingEps": 66.0, "trailingPE": 25.0, "priceToBook": 7.0}
        balance_sheet = None
        quarterly_balance_sheet = None

    with patch.object(FundamentalEngine, "_resolve_yf_ticker",
                      return_value=(_Tkr(), "2330.TW")), \
         patch("engines.official_fundamentals.get_official_fundamentals",
               return_value=dict(OFFICIAL_2330)), \
         patch.object(FundamentalEngine, "get_precise_debt_ratio",
                      return_value={"status": "insufficient_data"}):
        snap = FundamentalEngine.get_fundamental_snapshot("2330")
    assert snap["eps_ttm"] == 66.0       # TTM 來自 trailingEps
    assert snap["eps_ytd"] == 78.75      # 累計獨立欄位
    assert "trailingPE" in snap["pe_denominator"]


def test_official_pe_denominator_labelled_when_filled():
    from engines.fundamental_engine import FundamentalEngine

    class _Tkr:
        info = {"trailingEps": 66.0}  # 無 trailingPE -> 官方 PE 補強
        balance_sheet = None
        quarterly_balance_sheet = None

    with patch.object(FundamentalEngine, "_resolve_yf_ticker",
                      return_value=(_Tkr(), "2330.TW")), \
         patch("engines.official_fundamentals.get_official_fundamentals",
               return_value=dict(OFFICIAL_2330)), \
         patch.object(FundamentalEngine, "get_precise_debt_ratio",
                      return_value={"status": "insufficient_data"}):
        snap = FundamentalEngine.get_fundamental_snapshot("2330")
    assert snap["pe_ttm"] == 21.58
    assert "官方本益比" in snap["pe_denominator"]
    assert "非累計" in snap["pe_denominator"]


def test_dcf_refuses_ytd_only_base():
    from engines.fundamental_engine import FundamentalEngine
    snap = FundamentalEngine._snapshot_from_official("2330", "2330", OFFICIAL_2330)
    with patch.object(FundamentalEngine, "get_fundamental_snapshot",
                      return_value=snap):
        report = FundamentalEngine.build_dcf_valuation_report("2330", 0.15, 0.07)
    assert report["status"] == "unavailable"
    assert "TTM" in report["message"] and "78.75" in report["message"]


def test_close_date_notice_kinds():
    from engines.ui_stock_workspace import LOGIC_VERSION, close_date_notice
    assert LOGIC_VERSION == 79
    assert close_date_notice("2026-12-24", "2026-12-24")[0] == "closed"
    kind, msg = close_date_notice("2026-12-28", "2026-12-24", True)
    assert kind == "intraday_estimate" and "盤中估計" in msg and "未" in msg
    kind, msg = close_date_notice("2026-12-23", "2026-12-24")
    assert kind == "lagging" and "2026-12-23" in msg and "2026-12-24" in msg
    assert close_date_notice("2026-12-28", "2026-12-24")[0] == "mismatch"
    assert close_date_notice(None, "2026-12-24")[0] == "unknown"
    assert close_date_notice("2026-12-24", None)[0] == "unknown"
    # UI 有接上警示與 EPS 雙欄標籤
    ui = (ROOT / "engines/ui_stock_workspace.py").read_text(encoding="utf-8")
    assert "close_date_notice(" in ui and "st.warning(_notice_msg)" in ui
    assert "EPS (累計, YTD" in ui and "本益比分母口徑" in ui


def test_scan_workspace_extracted():
    mod = (ROOT / "engines/ui_scan_workspace.py").read_text(encoding="utf-8")
    assert "LOGIC_VERSION = 78" in mod
    assert "def render_scan_workspace" in mod
    assert "ui_scan_workspace" in APP and "min_logic_version=78" in APP
    assert 'st.button("📡 啟動條件篩選' not in mod  # 側欄按鈕仍在 app.py
    assert "查看完整篩選結果" in mod and "查看完整篩選結果" not in APP


def test_tdr_section_classified_official_non_etf():
    from engines.stock_directory_engine import StockDirectoryEngine as S
    html = """<table>
    <tr><th>有價證券代號及名稱</th><th>國際證券辨識號碼(ISIN Code)</th>
    <th>上市日</th><th>市場別</th><th>產業別</th><th>CFICode</th></tr>
    <tr><td>存託憑證</td><td></td><td></td><td></td><td></td><td></td></tr>
    <tr><td>9103 美德醫療-DR</td><td>TW0009103000</td><td>2002/12/13</td>
    <td>上市</td><td>存託憑證</td><td>EDXXXX</td></tr>
    <tr><td>9136 巨騰-DR</td><td>TW0009136000</td><td>2009/12/31</td>
    <td>上市</td><td>存託憑證</td><td>EDXXXX</td></tr>
    <tr><td>ETF</td><td></td><td></td><td></td><td></td><td></td></tr>
    <tr><td>0050 元大台灣50</td><td>TW0000050004</td><td>2003/06/30</td>
    <td>上市</td><td>ETF</td><td>CEXXXX</td></tr>
    </table>"""
    df = S._extract_market_records(html, "listed")
    by_code = {r["code"]: r for _, r in df.iterrows()}
    for code in ("9103", "9136"):
        assert by_code[code]["is_etf"] is False
        assert by_code[code]["etf_classification_status"] == "official"
    assert by_code["0050"]["is_etf"] is True


def test_mops_material_and_exdividend_parsers():
    from engines.official_fundamentals import (
        parse_exdividend_rows, parse_material_info_rows)
    m = parse_material_info_rows([{
        "發言日期": "1151227", "發言時間": "111936", "公司代號": "6873",
        "公司名稱": "泓德能源", "主旨 ": "公告本公司法人董事改派代表人",
        "符合條款": "第6款", "事實發生日": "1151227"}])
    assert m["6873"][0]["subject"] == "公告本公司法人董事改派代表人"
    assert m["6873"][0]["clause"] == "第6款"
    m2 = parse_material_info_rows(
        [{"發言日期": "1151227", "SecuritiesCompanyCode": "3489",
          "CompanyName": "長耀地產", "主旨": "更名公告", "符合條款": "第53款"}],
        code_key="SecuritiesCompanyCode", name_key="CompanyName")
    assert m2["3489"][0]["subject"] == "更名公告"
    e = parse_exdividend_rows([{"Date": "1160107", "Code": "00400A",
                                "Exdividend": "息", "CashDividend": "0.5"}])
    assert e["00400A"][0]["cash_dividend"] == 0.5
    ui = (ROOT / "engines/ui_stock_workspace.py").read_text(encoding="utf-8")
    assert "material_info_today" in ui and "mopsov.twse.com.tw" in ui
    ev = (ROOT / "engines/ui_event_workspace.py").read_text(encoding="utf-8")
    assert "t187ap04" in ev and "不爬取" in ev


def test_official_bulletin_links_concept_only():
    from engines.ui_overview_workspace import LOGIC_VERSION, OFFICIAL_BULLETIN_LINKS
    assert LOGIC_VERSION == 82
    labels = [x[0] for x in OFFICIAL_BULLETIN_LINKS]
    for kw in ("注意股", "處置股", "除權除息", "重大訊息"):
        assert any(kw in x for x in labels)
    # 連結一律官方替代來源，不連 MoneyDJ、不抓專有內容
    for _label, url in OFFICIAL_BULLETIN_LINKS:
        assert "moneydj" not in url
        assert any(d in url for d in ("twse.com.tw", "tpex.org.tw"))
    ui = (ROOT / "engines/ui_overview_workspace.py").read_text(encoding="utf-8")
    assert "公佈欄（官方來源）" in ui and "全球收盤摘要" in ui
