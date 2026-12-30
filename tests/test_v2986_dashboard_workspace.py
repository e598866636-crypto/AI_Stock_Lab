"""v2.9.94：TQAI 儀表板專屬工作區。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = (ROOT / "app.py").read_text(encoding="utf-8")
MOD = (ROOT / "engines/ui_dashboard_workspace.py").read_text(encoding="utf-8")


def test_version_and_sidebar_order():
    assert 'APP_VERSION = "v2.11.9"' in APP
    assert '"🏠 市場總覽", "📋 TQAI 儀表板", "🎯 Anna 策略候選"' in APP
    assert "min_logic_version=94" in APP


def test_dashboard_sections_present():
    for label in ["今日重點", "指數趨勢", "盤後籌碼", "法人連續買賣超",
                  "自選清單", "每日筆記", "系統快照"]:
        assert label in MOD
    assert "LOGIC_VERSION = 97" in MOD
    # 總覽卡（法人Top10/類股/漲跌/成交）與籌碼/自選模組複用
    assert "_render_dashboard_cards" in MOD
    assert "render_chip_workspace" in MOD
    assert "render_watchlist_notes" in MOD


def test_missing_explicit_no_fabrication():
    assert "缺項" in MOD and "不估計" in MOD
