# TQAI v2.9.85

- TPEx 525 根因修復：上櫃每日收盤/注意/處置端點帶 `response=json` 會失敗（525），實測移除即正常（2026-12-28 上櫃收盤表 1,025 列）。dashboard_overview、streak_stats 官方收盤、notice_disposal 上櫃端點移除該參數；OpenAPI 替代端點實測逾時不採用。
- 儀表板歷史累積寫入程式 DB：`dashboard_daily_history` 表（date+JSON），總覽抓取成功自動寫入、同日覆寫，`load_dashboard_history` 讀回；無資料日期不寫、不編造。
- 熱重載守衛全面盤點：所有 ui_* 模組 LOGIC_VERSION 同步 85（format/sanitize 維持 711），app 守衛門檻同步，ui_search_helpers 補 LOGIC_VERSION 與守衛。
