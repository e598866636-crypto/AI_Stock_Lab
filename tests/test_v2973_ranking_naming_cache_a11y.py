"""v2.9.73：市場排行拆分第五步、舊工作區名稱顯示改新名、籌碼中心
三頁籤快取、無障礙/手機版面。導航值（舊名）保留映射，顯示文字改新名。
"""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP = (ROOT / "app.py").read_text(encoding="utf-8")
OVERVIEW = (ROOT / "engines/ui_overview_workspace.py").read_text(encoding="utf-8")
RANKING = (ROOT / "engines/ui_ranking_workspace.py").read_text(encoding="utf-8")
CHIP = (ROOT / "engines/ui_chip_workspace.py").read_text(encoding="utf-8")  # v2.9.80 拆分收尾


def test_version_v2973_everywhere():
    assert 'APP_VERSION = "v2.11.1"' in APP
    assert "ENTERPRISE · {APP_VERSION}" in APP  # v2.9.85 副標統一 APP_VERSION
    assert "v2.9.72" not in APP.split("APP_VERSION")[1].split("def _stale_guard")[0]
    assert (ROOT / "VERSION.txt").read_text(encoding="utf-8").strip() == \
        "TQAI Pro Enterprise v2.11.1"


def test_ranking_extracted_with_hot_reload_guard():
    assert "LOGIC_VERSION = 111" in RANKING
    assert "def render_ranking_workspace" in RANKING
    assert '_ensure_fresh_module(\n        "engines.ui_ranking_workspace"' in APP
    assert "min_logic_version=94" in APP
    # 排行渲染本體已離開 app.py（趨勢交集/產業熱力圖只在模組內）
    assert "趨勢條件交集（本機快取）" in RANKING
    assert "趨勢條件交集（本機快取）" not in APP
    assert "產業資金熱力圖" in RANKING


def test_old_workspace_names_not_displayed():
    # 舊入口名稱不得作為顯示文字（導航值/映射除外，見下）
    for src in (APP, OVERVIEW, RANKING):
        for old in ("操作區", "戰情室", "盤後籌碼快報", "連買連賣統計",
                    "排行榜", "個股深度", "自動資料更新", "修復中心",
                    "新聞中心", "百倍股", "K-Zone", "健檢",
                    "前往資料品質中心", "前往資料同步", "先到資料同步",
                    "請前往資料品質中心", "詳見資料品質中心"):
            assert old not in src, old
    # 新名顯示
    for new in ("📊 籌碼中心・連續動能", "📰 籌碼中心・盤後報告",
                "🔁 籌碼中心・法人連續買賣超", "🗂️ 資料管理・同步",
                "🗂️ 資料管理・品質診斷"):
        assert new in APP, new
    # 導航映射保留：舊值仍可達
    for target in ('"📊 籌碼分析"', '"📰 盤後籌碼報告"', '"🔁 法人連續買賣超"',
                   '"🤖 資料同步"', '"🧰 資料品質中心"'):
        assert target in APP, target
    assert "format_func=lambda _t:" in APP  # 顯示改名、值不變


def test_chip_center_tab_caching_and_stale_guards():
    # 三頁籤皆有快取：盤後報告 cache_data、連續動能 session 結果+簽章、
    # 法人連續買賣超 cache_data（DB 簽章失效）、籌碼日報/大戶持股 cache_data
    assert "@st.cache_data(ttl=1800" in APP  # 盤後報告/籌碼日報
    assert "def _chip_daily_cached" in APP
    assert "def _large_holder_cached" in APP
    assert "def _streak_summary_cached" in APP
    assert "_db_cache_signature()" in APP
    assert 'st.session_state["chip_flow_signature"]' in APP
    assert "條件已變更（回溯天數／顯示前 N 名／使用快取）" in APP
    assert "rank_result_top_n" in RANKING
    assert "條件已變更（每類別顯示前 N 名）" in RANKING
    # 法人連續買賣超 stale 簽章含排序
    assert "(_actor, _fmode, _fdays, _sort_by)" in CHIP
    # 載入提示
    assert "切換頁籤不重抓" in APP + CHIP and "切換頁籤不重算" in APP + CHIP


def test_accessibility_mobile_css():
    assert "min-height:44px" in APP  # 觸控目標
    assert "overflow-x:auto" in APP  # 表格/頁籤橫向捲動
    assert "@media (max-width: 720px)" in APP
    assert "prefers-reduced-motion" in APP
    assert ":focus-visible" in APP
    assert "#a8c0d8" in APP  # 深色底次要文字對比提升
    # 頁籤 radio 有可見標籤（非 collapsed）
    chip_radio = APP.split('st.radio("籌碼中心頁籤"')[1].split(")")[0]
    assert "label_visibility" not in chip_radio
