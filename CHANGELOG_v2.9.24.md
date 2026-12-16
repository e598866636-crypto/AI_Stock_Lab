# CHANGELOG — TQAI Pro Enterprise v2.9.24（P2 修正）

承接 v2.9.23，處理盤點 P2 項目：

1. **借券資料接上**：確認 TWSE TWT72U 端點（`https://www.twse.com.tw/rwd/zh/lending/TWT72U`，2026-12-16 實測），實作 `fetch_securities_lending_single_day()` 與 `compute_lending_streaks()`，不再是 not_implemented 骨架。
2. **大戶持股歷史補齊**：以 TDCC 來源同步，shareholding_snapshot_history 由 0 列補至 4,155 列（最新 2026-12-11）。
3. **靜默吞錯改寫 log**：app.py、auto_data_sync、chip_engine 的 `except Exception: pass` 改為 `logger.exception(...)`。
4. **requirements 鎖版區間**：以 2026-12-16 實測組合（streamlit 1.68／pandas 3.1.2／numpy 2.5.5／yfinance 1.8 等，188 項測試通過）訂上下界。
5. **CI 跑真測試**：.github/workflows/ci.yml 安裝依賴後跑 compileall、腳本 smoke、pytest 與 golden regression（Python 3.11/3.12）。
6. **Golden 凍結資料**：以 2026-12-16 資料庫行情凍結 7 檔 raw parquet 與 snapshots，run_golden.py 可離線執行。

未處理（P3）：app.py 拆模組、回測成交/成本模型、研究面樣本外驗證、舊 repo 封存。
