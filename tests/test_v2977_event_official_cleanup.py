"""v2.9.77：事件研究拆分、官方基本面補強、舊資料列清理、版本同步。"""
import os
import sqlite3
from pathlib import Path

os.environ.setdefault("TQAI_DISABLE_OFFICIAL_FUNDAMENTALS", "1")
ROOT = Path(__file__).resolve().parent.parent
APP = (ROOT / "app.py").read_text(encoding="utf-8")


def test_version_synced():
    assert 'APP_VERSION = "v2.12.6"' in APP
    assert "v2.12.6" in (ROOT / "VERSION.txt").read_text(encoding="utf-8")
    assert (ROOT / "CHANGELOG_v2.9.77.md").exists()


def test_event_workspace_extracted():
    mod = (ROOT / "engines/ui_event_workspace.py").read_text(encoding="utf-8")
    assert "LOGIC_VERSION = 94" in mod
    assert "def render_event_workspace" in mod
    assert "ui_event_workspace" in APP
    assert "突破事件盤點 — 第一階段彙總" in mod
    assert "突破事件盤點 — 第一階段彙總" not in APP


def test_official_parsers():
    from engines.official_fundamentals import (
        parse_eps_rows, parse_revenue_rows, parse_valuation_rows)
    v = parse_valuation_rows(
        [{"Code": "2330", "PEratio": "21.58", "DividendYield": "1.04",
          "PBratio": "7.86", "Date": "1151224"}],
        code_key="Code", pe_key="PEratio", yield_key="DividendYield",
        pb_key="PBratio")
    assert v["2330"]["pe_ratio"] == 21.58
    r = parse_revenue_rows([{"公司代號": "2464", "資料年月": "11511",
                             "營業收入-當月營收": "1,177,686",
                             "營業收入-去年同月增減(%)": "109.94"}])
    assert r["2464"]["monthly_revenue_thousand"] == 1177686
    e = parse_eps_rows([{"公司代號": "2464", "年度": "115", "季別": "3",
                         "基本每股盈餘（元）": "3.57"}])
    assert e["2464"]["eps_basic_cumulative"] == 3.57
    # 缺值不編造
    assert parse_valuation_rows([{"Code": "9999", "PEratio": "-"}],
                                code_key="Code", pe_key="PEratio",
                                yield_key="DividendYield",
                                pb_key="PBratio")["9999"]["pe_ratio"] is None


def test_official_disabled_returns_unavailable():
    from engines.official_fundamentals import get_official_fundamentals
    assert get_official_fundamentals("2330")["status"] == "unavailable"


def test_legacy_cleanup_dry_run_and_apply(tmp_path):
    from engines.legacy_cleanup import apply_cleanup, scan_legacy_rows
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE stock_prices (ticker TEXT, date TEXT, open REAL,"
                 " high REAL, low REAL, close REAL, volume REAL)")
    conn.executemany("INSERT INTO stock_prices VALUES (?,?,?,?,?,?,?)", [
        ("2330", "2026-12-24", 1, 2, 1, 2, 100),
        ("2330", "2027-01-05", 1, 2, 1, 2, 100),   # 未來
        ("2317", "2026-12-24", 1, 1, 2, 2, 100),   # high<low
        ("2317", "2026-12-23", 1, 2, 1, 2, 0),     # 零量
    ])
    conn.commit(); conn.close()
    report = scan_legacy_rows(str(db), today="2026-12-28")
    assert report["counts"]["future_date"] == 1
    assert report["counts"]["invalid_ohlc"] == 1
    assert report["counts"]["zero_or_null_volume"] == 1
    # dry-run 不刪
    assert scan_legacy_rows(str(db), today="2026-12-28")["total_rows"] == 4
    out = apply_cleanup(str(db), today="2026-12-28")
    assert out["deleted"]["future_date"] == 1
    # 零量預設保留
    assert scan_legacy_rows(str(db), today="2026-12-28")["total_rows"] == 2
