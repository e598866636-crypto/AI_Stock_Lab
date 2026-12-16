# CHANGELOG — TQAI Pro Enterprise v2.9.23（P1 修正）

承接 v2.9.22，修正 2026-12-16 盤點的 P1 四項：

1. **ETF 分類狀態**：stock_directory 2,733 列 etf_classification_status 補正為 official、etf_source=TWSE ISIN；`scripts/refresh_stock_directory.py` 寫入時同步寫這兩欄（OpenAPI 備援時標 unknown，不冒充官方）。
2. **sync_metadata 同步**：補正為 2026-12-16 與實際列數；`scripts/update_market_data.py` 寫入後自動同步 sync_metadata。
3. **版本標示一致**：app.py 畫面 6 處 v2.9.20 改為 v2.9.23，README 狀態段更新，VERSION.txt 更新。
4. **休市日假列清除**：2026-10-23 為休市日，Yahoo 對 24 檔個股塞了平盤零量列、指數無列，造成對齊缺口。已刪除該 24 列假資料（經 TWSE 官方指數歷史確認當日無交易）；update_market_data.py 之後自動跳過平盤零量列。

資料庫現況：25 檔行情至 2026-12-16、stock_directory 2,733 列（ETF 378 檔，official）。
未處理（P2/P3）：chip_flow 未確認端點、shareholding 0 列、靜默吞錯、requirements 鎖版、CI 跑 pytest、golden 凍結資料。
