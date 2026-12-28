"""v2.9.67 專業化改名：工作區新名存在、舊行銷詞不殘留於 app 顯示字串。"""
import pathlib

APP = pathlib.Path(__file__).resolve().parents[1] / "app.py"
SRC = APP.read_text(encoding="utf-8") + (APP.parent / "engines/ui_stock_workspace.py").read_text(encoding="utf-8")  # v2.9.75 個股渲染抽離

NEW_MODES = ["🏠 市場總覽", "🎯 Anna 策略候選", "🔍 個股分析", "🏆 市場排行",
             "📊 籌碼分析", "📰 盤後籌碼報告", "🔁 法人連續買賣超",
             "📡 條件篩選（自訂清單）", "🌍 總經監測", "📰 新聞監測（自選股）",
             "🔬 事件研究（實驗）", "📈 長期複利研究（實驗）", "🤖 資料同步", "🧰 資料品質中心"]
OLD_TERMS = ["戰情室", "操作區", "百倍股", "飆股", "多智能體", "連買連賣",
             "籌碼快報", "新聞中心", "修復中心", "自動資料更新", "個股深度",
             "趨勢狀態分數", "決策中樞", "選股大師", "誘盤", "排行榜"]


def test_new_workspace_names_present():
    for name in NEW_MODES:
        assert name in SRC, name


def test_old_marketing_terms_absent_in_app():
    for term in OLD_TERMS:
        assert term not in SRC, term


def test_score_display_names():
    assert "趨勢強度指數" in SRC
    assert "轉強/轉弱" in SRC
