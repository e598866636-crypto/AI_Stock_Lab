# TQAI v2.9.96
- 選股策略保存與名單 diff（XQ/WantGoo 公開功能使用方式原創實作）：新增 engines/strategy_store.py，保存策略名稱＋硬性篩選參數＋通過名單＋執行日進 saved_screen_strategies（同名更新為最新一次、diff 對象明示為上次保存 vs 本次）；條件篩選工作區硬性篩選後新增「💾 選股策略保存與名單變化」區塊，顯示新增/移除/續留檔數、名單週轉率與代碼清單，可刪除。雲端不持久明示。
- 回測報告五卡（FinLab/XQ 公開呈現方式原創實作）：engines/backtest_report.py 純函數把回測 summary 整理為報酬/風險/交易品質/成本與執行假設/可信度警示五卡，缺欄位明示資料不足不以 0 冒充，交易 <10/<30 筆可信度分級、樣本內警示恆顯示；個股頁樣本內回測後新增五卡 expander。
- Bar Replay 回放訓練（TradingView 公開功能使用方式原創實作）：engines/bar_replay.py 逐根揭露、統計只用游標以前列（截斷不變性測試驗證未來不洩漏），MA20/60 與量比不足明示；個股頁多子圖後新增回放 expander（游標 slider、收盤線圖、近 10 根表）。
- PIT 生效日紀律（FinLab 概念原創實作）：engines/pit_discipline.py，月營收次月 10 日/季報法定期限保守生效日推估（明示推估口徑）、asof_filter 嚴格排除未來與缺生效日列並計數、訊號日不得為未來或早於資料日；訊號帳本 freeze_signals 與策略保存 run_date 套用未來日禁止凍結/保存。
- 熱重載守衛：四新模組 LOGIC_VERSION=96，ui_scan_workspace 94→96、ui_stock_workspace/signal_ledger 升 96，app.py 篩選/個股守衛 min_logic_version=96；新模組以 LOGIC_VERSION 檢查＋reload 守衛取用。
- 新增 tests/test_v2996_features.py（保存/更新/diff/刪除、未來日拒絕、五卡缺項與可信度分級、回放不洩漏未來、PIT 生效日與 asof 過濾、帳本未來日拒絕）；既有測試版本斷言 v2.9.95→v2.9.96。
