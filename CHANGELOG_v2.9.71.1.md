# TQAI v2.9.71.1 熱修

- 修復 Streamlit Cloud 熱重載 ImportError：v2.9.70 起 app.py 頂層新增
  `from engines.ui_format_helpers import format_percent_value` 等新名稱，
  雲端沿用 sys.modules 舊模組導致 app 無法啟動（遠端檔案本身完整，
  v2.9.71 亦含同一問題）。
- app.py 改為 from-import 前以 `_ensure_fresh_module` 檢查所需名稱與
  LOGIC_VERSION，缺失即 reload 磁碟新版；涵蓋 ui_search_helpers、
  ui_format_helpers、ui_display_sanitize。
- ui_format_helpers / ui_display_sanitize 新增 LOGIC_VERSION = 711。
- 新增 tests/test_hotfix_import_guard.py 模擬舊模組情境。
