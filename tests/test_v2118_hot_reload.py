"""v2.11.9：雲端熱重載舊模組/舊快取未生效修復。"""
import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_operation_desk_has_logic_version_and_strategy_guards_it():
    import engines.operation_desk as od
    assert od.LOGIC_VERSION >= 119
    src = (ROOT / "engines/ui_strategy_workspace.py").read_text(encoding="utf-8")
    assert 'getattr(_od, "LOGIC_VERSION", 0) < 119' in src
    assert "reload(_od)" in src
    # 不得再無守衛 from-import 舊模組
    assert "from engines.operation_desk import" not in src


def test_stale_operation_desk_module_is_reloaded():
    import engines.operation_desk as od
    old = od.LOGIC_VERSION
    od.LOGIC_VERSION = 0  # 模擬雲端舊模組
    try:
        mod = sys.modules["engines.operation_desk"]
        if getattr(mod, "LOGIC_VERSION", 0) < 119:
            mod = importlib.reload(mod)
        assert mod.LOGIC_VERSION >= 119
        assert hasattr(mod, "select_picks")
    finally:
        if od.LOGIC_VERSION != old:
            importlib.reload(od)


def test_board_cache_keys_include_logic_version():
    src = (ROOT / "engines/ui_ranking_workspace.py").read_text(encoding="utf-8")
    assert src.count("(_db_mtime, LOGIC_VERSION)") >= 8
    assert "(_db_mtime)" not in src
    ssrc = (ROOT / "engines/ui_strategy_workspace.py").read_text(encoding="utf-8")
    assert "_desk_scan(_db_mtime2, LOGIC_VERSION)" in ssrc


def test_app_guards_bumped():
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.11.9"' in app
    assert "min_logic_version=119" in app
    assert "min_logic_version=96" in app
