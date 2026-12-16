# TQAI Pro Enterprise v2.9.17 — 快速開始與操作改良

## 本版重點

此版本著重改善操作工作流及資料維護中心：可搜尋工作區、首頁下一步提示、五步驟資料維護、可讀診斷表格及報告匯出。也補強舊版 SQLite schema 的行情欄位相容與隔離記錄查閱。

## Windows 啟動

解壓整個 ZIP，進入內層 `15` 專案資料夾，雙擊 `啟動TQAI.bat`。首次啟動會建立 `.venv` 並安裝 `requirements.txt`；需要網路連線。如果已有虛擬環境且 requirements 有新增/更新，請手動執行：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

網站通常會開在 `http://localhost:8501`。保持啟動用的命令視窗開啟，關閉時在視窗按 `Ctrl+C`。

## 網站操作流程

### 1. 操作總覽

首頁提供資料品質、快取股票數、行情筆數、資料最新日期及待處理項目。若資料狀態為 `STALE` 或 `BLOCKED`，首頁會直接建議先去「資料修復中心」；若狀態為 `UNKNOWN`，不會將其顯示成成功。

### 2. 工作區導覽

在左側「選擇工作區」使用選單，可輸入關鍵字快速查找個股分析、全台股掃描、排行榜、籌碼、總經、新聞、事件研究、百倍股研究或資料修復中心。

### 3. 資料修復中心

**診斷總覽：** 查看警示代碼、嚴重程度及說明。診斷是唯讀操作。

**同步官方來源：**
- 股票名錄：同步上市／上櫃／興櫃名稱與市場別；證券種類資料失敗時，ETF 身分仍會標示未知。
- TDCC 集保持股：每週快照首次只建立基準；需要至少兩個不同報告日期才能比較持股變化。
- 事件 ETF 分類：僅回填有官方來源證據的分類；當前分類不可直接當作事件日歷史分類。

**修復行情：** 展示不合格 OHLCV 列及原因。執行修復前必須備份 `data/tqai.db`；程式會先保存原始列並嘗試來源刷新，無法驗證的列才會隔離。不可用鄰近價格猜補。

**詳細資料：** 分別檢視行情品質、名錄與 ETF 分類、集保持股歷史、事件統計、隔離資料和外部來源狀態。

**匯出報告：** 下載 JSON 全報告或 Markdown 摘要。建議資料同步前後各保存一份，方便比較實際改善。

### 4. 告警狀態解讀

| 狀態 | 意義 | 建議動作 |
|---|---|---|
| `OK` | 未發現目前已知的重大資料問題 | 仍需驗證策略預測能力 |
| `DEGRADED` | 有資料覆蓋或研究證據缺口 | 查閱警示與來源同步狀態 |
| `STALE` | 行情日期過舊 | 更新行情，舊資料僅供歷史分析 |
| `BLOCKED` | 無法安全使用的資料／結構錯誤 | 暫停依賴受影響結果，先修復 |
| `UNKNOWN` | 健康檢查未能提供完整結論 | 重新診斷，不視為通過 |

## 執行測試

```powershell
.\.venv\Scripts\python.exe -m pip install pytest
.\.venv\Scripts\python.exe -m compileall -q .
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m research.data_maintenance --audit
```

v2.9.17 目前程式測試結果：**142 passed**。資料品質報告仍可能是 `STALE`，這不代表測試失敗，而是包內行情資料日期較舊。真實 Streamlit 瀏覽器操作、官方資料同步及策略樣本外獲利能力尚未由建置環境完成驗證。

## 備份與資料安全

替換版本前先備份 `data/tqai.db`、`research/output`、`logs` 和 `data/decision_journal.jsonl`（若存在）。不要直接覆蓋唯一的本機資料庫。未知 ETF 身分、缺失的持股歷史及不可驗證的行情都應維持未知/缺失，不得轉成 `False` 或 0。
