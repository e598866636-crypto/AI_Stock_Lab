# CHANGELOG — TQAI Pro Enterprise v2.9.22（完整版：行情下載穩定性）

承接 v2.9.21（修正「掃描失敗，所有股票皆無法取得資料」），本版補齊其餘問題。

## 發現並修正的關鍵錯誤
v2.9.21 以為 yfinance 會把錯誤寫進 `yfinance.shared._ERRORS`。實測 yfinance 1.7.0 並非如此：
`download()` 遇到 DNS／斷線／限流只回傳空表，原因只寫進名為 `yfinance` 的 logger；`Ticker.history()` 則直接丟例外。
本版改為攔截該 logger（`engines/yf_error_capture.py`），並以真實 yfinance 在斷網環境驗證可取得「Could not resolve host」。

## 修改
1. **掃描路徑預設 `repair=False`**（`DataEngine.get_stock_data(..., repair=False)`）：每檔只送必要請求，降低限流機率。需要修復時傳 `repair=True`（失敗自動退回 False）。批次資料同步仍固定先用 `repair=True`。
2. **統一兩條下載路徑**：`DataEngine`（單檔）與 `AutoDataSyncEngine._download`（批次）使用相同的備援／退避／錯誤攔截邏輯（repair 退回、限流退避 2s/4s、非限流錯誤短暫重試、空表且無錯誤則不重試）。
3. **掃描提早中止**：連續 3 檔因「下載行情失敗」（網路／DNS／限流）時停止，其餘列入失敗清單並註明「已中止」，避免白等逾時、避免加重 Yahoo 限流。可用 `abort_after_network_failures` 調整（0 = 關閉）。
4. **不再靜默吞錯**：行情快取讀／寫、大盤下載失敗改為寫入 `logs/tqai.log`。
5. **測試隔離**：新增根目錄 `conftest.py`，測試一律寫入暫存 log／資料庫；新增環境變數 `TQAI_LOG_DIR`、`TQAI_DB_PATH`。測試不再污染正式 `logs/tqai.log` 與 `data/tqai.db`。
6. **診斷工具**：`診斷行情連線.bat`／`tools/diagnose_data_source.py`，依序檢查套件版本、代理、DNS、HTTPS、yfinance 下載、本機資料庫，並印出每一步的真實錯誤。
7. **`requirements.txt`**：`yfinance>=1.0`（以 1.7.0 驗證）。

## 打包變更（請注意）
- 本包**不含** `data/tqai.db` 與 `logs/tqai.log`。舊包內的資料庫行情僅到 2026-07-31、股票目錄為空，且測試曾污染 log。程式會自動建立資料庫；若你已有自己的資料庫，直接覆蓋程式檔即可，資料不會被動到。
- 全新安裝請先到「自動資料更新」頁同步一次，再執行掃描（掃描優先讀本機快取）。

## 測試
- 188 項通過（新增 14 項：限流重試、repair 退回、上櫃後綴、history 備援、logger 錯誤攔截、批次同步備援、掃描提早中止與計數重置等）。
- 以真實 yfinance 1.7.0 在斷網環境端對端驗證：掃描會列出真正原因並提早中止。
- 掃描流程以內附資料庫（快取）驗證可正常產出結果。

## 未完成／限制
- 本建置環境無法連線 Yahoo Finance，**未做真實行情下載成功路徑的測試**，也未做 Streamlit 瀏覽器操作測試。
- 未加入「連網失敗時改用過期快取」：用舊價格計算買賣訊號有風險，需另行決定並在畫面明確標示資料日期。
- 掃描路徑預設不修復後寫入快取的資料可能與批次同步（repair=True）略有差異；以批次同步結果為準。
