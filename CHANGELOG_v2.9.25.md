# CHANGELOG — TQAI Pro Enterprise v2.9.25（P3 第一批）

1. **app.py 拆分第一步**：股票搜尋解析（_resolve_stock_search／_resolve_custom_scan_list）移至 engines/ui_search_helpers.py，純邏輯可獨立測試，app.py 以原名 import，行為不變。
2. **回測滑價模型**：BacktestEngine 新增 slippage_bps（買進加價、賣出/停損/停利減價），補上費稅之外缺的成交成本；預設 0 維持舊口徑相容，實務評估建議傳 5。
3. **樣本外分段驗證報告**：以凍結行情對 7 檔跑核心 pipeline + 分段回測，結果見 docs/WALK_FORWARD_2026-12-16.md。分段驗證不等於嚴格 walk-forward（參數未在訓練段調校），報告有明講。

未完成：app.py 其餘頁面拆分、漲跌停無法成交模型、研究面多重嘗試校正、舊 repo 封存（需 GitHub 設定權限）。
