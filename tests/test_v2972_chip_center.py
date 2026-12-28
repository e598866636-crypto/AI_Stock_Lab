"""v2.9.72：籌碼中心合併、實驗標示、總覽拆分。"""
import pathlib
SRC = pathlib.Path("app.py").read_text(encoding="utf-8") if pathlib.Path("app.py").exists() else pathlib.Path("../app.py").read_text(encoding="utf-8")

def test_chip_center_single_entry():
    assert '"📊 籌碼中心"' in SRC
    assert 'key="chip_center_tab"' in SRC
    # mode_options 不再含三個獨立入口（頁籤清單除外）
    opts = SRC.split("mode_options = [")[1].split("]")[0]
    assert "籌碼中心" in opts and "盤後籌碼報告" not in opts

def test_experiment_labels():
    assert "🔬 事件研究（實驗）" in SRC
    assert "📈 長期複利研究（實驗）" in SRC
    # v2.9.79：複利實驗警示隨渲染抽至 ui_compound_workspace
    _compound = pathlib.Path("engines/ui_compound_workspace.py")
    if not _compound.exists():
        _compound = pathlib.Path("../engines/ui_compound_workspace.py")
    assert "🧪 實驗功能" in _compound.read_text(encoding="utf-8")

def test_overview_extracted():
    assert "render_overview_workspace" in SRC
    mod = pathlib.Path("engines/ui_overview_workspace.py")
    if not mod.exists():
        mod = pathlib.Path("../engines/ui_overview_workspace.py")
    assert "LOGIC_VERSION = 86" in mod.read_text(encoding="utf-8")

def test_mi_index_close_parser_honors_date():
    from datetime import date
    from engines.streak_stats import parse_twse_mi_index_close
    payload = {"stat": "OK", "date": "20261224", "tables": [
        {"title": "115年12月24日 每日收盤行情(全部)",
         "fields": ["證券代號", "證券名稱", "最高價", "最低價", "收盤價"],
         "data": [["2330", "台積電", "2140", "2095", "2,120"],
                  ["1591", "駿吉", "50", "44", "--"]]}]}
    closes, meta = parse_twse_mi_index_close(payload, date(2026, 12, 24))
    assert closes["2330"][0] == 2120.0 and meta["date"] == "2026-12-24"
    assert "1591" not in closes
