# TQAI v2.9.77

一次合併多項（只推送一次）：

1. **app.py 拆分第八步**：事件研究（實驗）渲染抽至 `engines/ui_event_workspace.py`
   （LOGIC_VERSION=77、熱重載守衛），app.py 2,554→2,430 行，行為不變。
2. **基本面官方補強**：新增 `engines/official_fundamentals.py`，以 TWSE/TPEx
   官方 OpenAPI 快照（BWIBBU_ALL/上櫃估值、月營收 t187ap05、一般業損益表
   t187ap06_L_ci）補 yfinance 缺值的本益比/股價淨值比/殖利率/EPS/月營收年增，
   僅填缺值並標來源；yfinance 全缺時改以官方快照組報告。
   限制：最新一期快照、財報僅一般業、上櫃月營收/EPS 覆蓋較弱，缺項明示不編造。
   實測 2026-12-28：2330 PE 21.58/PB 7.86/累計EPS 78.75、2464 EPS 3.57。
3. **舊資料列清理工具**：`tools/cleanup_legacy_rows.py` 預設 dry-run 盤點
   未來日期/無效 OHLC/零量/重複列；--apply 先備份再刪，零量預設保留。
   封裝 DB 盤點：29,351 列，未來/無效/重複皆 0，零量 27 列保留。
4. 文件與版本同步至 v2.9.77。
