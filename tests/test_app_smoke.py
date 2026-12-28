"""Streamlit 介面煙霧測試：14 個工作區都能渲染且不丟例外（v2.9.26 新增）。"""
import os

import pytest

os.environ.setdefault("TQAI_DISABLE_AUTO_UPDATE", "1")  # 煙霧測試不打網路同步

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest

MODES = ["🏠 操作總覽", "🎯 Anna 股票操作區", "🔍 個股深度分析", "📡 自訂清單掃描", "🏆 全市場排行榜",
         "📊 籌碼戰情室", "📰 盤後籌碼快報", "🔁 連買連賣統計", "🌍 總經戰情室", "📰 自選股新聞中心", "🔬 事件研究實驗室",
         "🚀 百倍股研究室", "🧰 資料修復中心", "🤖 自動資料更新"]


@pytest.mark.parametrize("mode", MODES)
def test_workspace_renders(mode):
    at = AppTest.from_file("../app.py", default_timeout=30)
    at.session_state["navigation_mode"] = mode
    at.run()
    assert not at.exception
