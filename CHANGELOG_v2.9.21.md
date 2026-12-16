# CHANGELOG — TQAI Pro Enterprise v2.9.21

## 修正：掃描時「所有股票皆無法取得資料」

### 根因
1. `DataEngine.get_stock_data()` 每檔股票先用 `history(period="1d")` 探測 `.TW`，探測失敗（含 Yahoo 速率限制、暫時性斷線）就被當成「不是上市股」而改試 `.TWO`，最後把任何暫時性錯誤都報成「查無股票代碼」。
2. 每檔股票至少 3 次 Yahoo 請求（探測、download、fast_info），掃描數十檔時容易觸發速率限制，之後所有股票連鎖失敗。
3. v2.9.19 起強制 `repair=True`，一旦修復流程出錯就沒有任何退路。
4. yfinance 的 `download()` 被限流或斷線時通常不丟例外、只回傳空表，原因存在 `yf.shared._ERRORS`；舊版沒讀取，真正原因全被吞掉。
5. 掃描頁全部失敗時只顯示一句籠統訊息，不顯示每檔的實際錯誤。

### 修改
- `engines/data_engine.py`
  - 移除 `history(period="1d")` 探測，直接依序下載 `.TW` / `.TWO`（每檔少 1 次請求）。
  - 新增 `_download_history()`：`repair=True` 失敗自動退回 `repair=False`，再退回 `Ticker.history()`；速率限制退避重試（2s、4s），其他暫時性錯誤短暫等待後重試。
  - 讀取 `yf.shared._ERRORS`，區分「真的查無資料」與「被限流／斷線」；被限流時不再浪費請求去試 `.TWO`。
  - 失敗訊息保留真正的例外類型與內容。
- `app.py`：掃描全部失敗時，顯示合併後的失敗原因統計、依原因給出處理建議，並附完整失敗清單。
- 新增 `tests/test_data_engine_download.py`（7 項回歸測試，不連外網）。

### 未變更
批次同步路徑（`auto_data_sync_engine._download`）、資料庫 schema、`auto_adjust=True` 設定、快取邏輯皆維持原樣。

### 限制
本建置環境無法連線 Yahoo Finance，未做真實外部下載測試；全部測試以假 yfinance 驗證流程。請在本機實際掃描一次確認。
