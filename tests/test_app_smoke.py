"""Streamlit 介面煙霧測試：13 個工作區＋資料管理兩頁籤共 14 種渲染不丟例外。

v2.9.68：資料同步＋資料品質中心合併為「🗂️ 資料管理」單一入口，
兩頁籤分別渲染，總渲染數維持 14。
"""
import os

import pytest

os.environ.setdefault("TQAI_DISABLE_AUTO_UPDATE", "1")  # 煙霧測試不打網路同步

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest

MODES = ["🏠 市場總覽", "🎯 Anna 策略候選", "🔍 個股分析", "📡 條件篩選（自訂清單）", "🏆 市場排行",
         "📊 籌碼分析", "📰 盤後籌碼報告", "🔁 法人連續買賣超", "🌍 總經監測", "📰 新聞監測（自選股）", "🔬 事件研究",
         "📈 長期複利研究"]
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
