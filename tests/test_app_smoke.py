"""Streamlit 煙霧測試：12 工作區＋籌碼中心三頁籤＋資料管理兩頁籤。

v2.9.72：籌碼三入口合併為「📊 籌碼中心」；事件/複利標示實驗。
"""
import os

import pytest

os.environ.setdefault("TQAI_DISABLE_AUTO_UPDATE", "1")
os.environ.setdefault("TQAI_DISABLE_OFFICIAL_FUNDAMENTALS", "1")  # 煙霧測試不打網路同步

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest

MODES = ["🏠 市場總覽", "📋 TQAI 儀表板", "🎯 Anna 策略候選", "🔍 個股分析", "📡 條件篩選（自訂清單）", "🏆 市場排行",
         "🌍 總經監測", "📰 新聞監測（自選股）", "🔬 事件研究（實驗）",
         "📈 長期複利研究（實驗）"]
CHIP_TABS = ["📊 籌碼分析", "📰 盤後籌碼報告", "🔁 法人連續買賣超"]
DATA_TABS = ["🤖 資料同步", "🧰 資料品質中心"]


@pytest.mark.parametrize("mode", MODES)
def test_workspace_renders(mode):
    at = AppTest.from_file("../app.py", default_timeout=30)
    at.session_state["navigation_mode"] = mode
    at.run()
    assert not at.exception


@pytest.mark.parametrize("tab", DATA_TABS)
def test_data_management_tab_renders(tab):
    at = AppTest.from_file("../app.py", default_timeout=30)
    at.session_state["navigation_mode"] = "🗂️ 資料管理"
    at.session_state["data_mgmt_tab"] = tab
    at.run()
    assert not at.exception


@pytest.mark.parametrize("tab", CHIP_TABS)
def test_chip_center_tab_renders(tab):
    at = AppTest.from_file("../app.py", default_timeout=30)
    at.session_state["navigation_mode"] = "📊 籌碼中心"
    at.session_state["chip_center_tab"] = tab
    at.run()
    assert not at.exception
