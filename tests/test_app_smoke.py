"""Streamlit 介面煙霧測試：14 個工作區都能渲染且不丟例外（v2.9.26 新增）。"""
import os

import pytest

os.environ.setdefault("TQAI_DISABLE_AUTO_UPDATE", "1")  # 煙霧測試不打網路同步

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest

MODES = ["🏠 市場總覽", "🎯 Anna 策略候選", "🔍 個股分析", "📡 條件篩選（自訂清單）", "🏆 市場排行",
         "📊 籌碼分析", "📰 盤後籌碼報告", "🔁 法人連續買賣超", "🌍 總經監測", "📰 新聞監測（自選股）", "🔬 事件研究",
         "📈 長期複利研究", "🧰 資料品質中心", "🤖 資料同步"]


@pytest.mark.parametrize("mode", MODES)
def test_workspace_renders(mode):
    at = AppTest.from_file("../app.py", default_timeout=30)
    at.session_state["navigation_mode"] = mode
    at.run()
    assert not at.exception
