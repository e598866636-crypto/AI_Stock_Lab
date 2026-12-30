"""v2.9.71.1 熱修：雲端熱重載舊模組 ImportError 防護。

根因：v2.9.70 app.py 頂層新增 from engines.ui_format_helpers import
format_percent_value 等新名稱，但 Streamlit Cloud 熱重載沿用
sys.modules 內的舊版模組，頂層 from-import 直接失敗、app 無法啟動。
修法：app.py 在 from-import 前以 _ensure_fresh_module 檢查所需名稱與
LOGIC_VERSION，缺失即 reload 磁碟新版。
"""
import ast
import importlib
import pathlib
import sys
import types

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP_SRC = (ROOT / "app.py").read_text(encoding="utf-8")


def _load_guard():
    tree = ast.parse(APP_SRC)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "_ensure_fresh_module":
            ns = {"_importlib": importlib}
            exec(compile(ast.Module(body=[node], type_ignores=[]), "app.py", "exec"), ns)
            return ns["_ensure_fresh_module"]
    raise AssertionError("app.py 缺 _ensure_fresh_module 守衛")


def test_guard_reloads_stale_module_missing_new_names():
    guard = _load_guard()
    real = importlib.import_module("engines.ui_format_helpers")
    stale = types.ModuleType("engines.ui_format_helpers")
    stale.format_metric_value = real.format_metric_value  # 舊版只有舊名稱
    sys.modules["engines.ui_format_helpers"] = stale
    try:
        mod = guard("engines.ui_format_helpers",
                    ("format_metric_value", "format_percent_value",
                     "institutional_participation_display"),
                    min_logic_version=711)
        assert hasattr(mod, "format_percent_value")
        assert hasattr(mod, "institutional_participation_display")
        assert mod.LOGIC_VERSION >= 711
    finally:
        sys.modules["engines.ui_format_helpers"] = real


def test_guard_before_from_import_and_versions():
    guard_pos = APP_SRC.index("_ensure_fresh_module(")
    assert "from engines.ui_format_helpers import" not in APP_SRC
    assert guard_pos < APP_SRC.index("format_percent_value = _ui_fmt")
    assert 'APP_VERSION = "v2.12.3"' in APP_SRC
    # ui_format_helpers v2.9.96 新增狀態標籤升 712；sanitize 維持 711
    assert "LOGIC_VERSION = 712" in (ROOT / "engines/ui_format_helpers.py").read_text(encoding="utf-8")
    assert "LOGIC_VERSION = 711" in (ROOT / "engines/ui_display_sanitize.py").read_text(encoding="utf-8")
