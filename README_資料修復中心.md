# TQAI Pro v2.9.16 — 資料修復中心操作手冊

## 建議順序

1. **先診斷，不先修復。** 在網頁左側選「🧰 資料修復中心」，按「重新執行完整診斷」，或於專案根目錄執行：
   ```powershell
   .\.venv\Scripts\python.exe -m research.data_maintenance --audit
   ```
2. **同步官方市場名錄。** 在網頁按「同步官方全市場名錄」，或執行：
   ```powershell
   .\.venv\Scripts\python.exe -m research.data_maintenance --refresh-directory
   ```
   目標來源是 TWSE/ISIN 的官方上市/上櫃/興櫃清單，以及官方證券種類欄位：
   - 上市：`https://isin.twse.com.tw/isin/C_public.jsp?strMode=2`
   - 上櫃：`https://isin.twse.com.tw/isin/C_public.jsp?strMode=4`
   - 興櫃：`https://isin.twse.com.tw/isin/C_public.jsp?strMode=5`
   - 官方證券種類：`https://isin.twse.com.tw/isin/e_single_main.jsp`

   三個市場清單全部通過最低筆數和解析檢查後才會替換完整名錄。若其中之一失敗，舊名錄保留；若只有官方證券種類來源失敗，名稱名錄仍會更新，但 ETF 身分維持未知並顯示 `degraded`。

3. **回填事件 ETF 身分。** 先確定官方名錄已更新，再執行：
   ```powershell
   .\.venv\Scripts\python.exe -m research.data_maintenance --backfill-event-etf
   ```
   回填僅採用 `etf_classification_status='official'` 且有明確 True/False 結果的名錄列。找不到官方證據的事件保留未知。此流程使用目前名錄；已下市或歷史上重分類的證券需點時名錄才能判定事件當日身份。

4. **同步 TDCC 集保持股。** 在網頁按「同步 TDCC 最新集保持股」，或執行：
   ```powershell
   .\.venv\Scripts\python.exe -m research.data_maintenance --sync-shareholding
   ```
   來源是 TDCC 每週全市場集保戶股權分散表：`https://opendata.tdcc.com.tw/getOD.ashx?id=1-5`（資料集說明：`https://data.gov.tw/dataset/11452`）。

   本機會保存每一有效報告日期的代碼、大戶級距 15 比例與級距 17 總人數/股數摘要。同一個 `(日期, 代碼)` 重複匯入會更新原列，不會增加一個假週期。第一次同步只建立基準；有至少兩個不同日期後才可比較變化。

5. **修復 OHLCV。** 先備份 `data/tqai.db`，檢視報告中的 `invalid_examples`，確認修復方式後，才執行：
   ```powershell
   .\.venv\Scripts\python.exe -m research.data_maintenance --repair-invalid-ohlcv --confirm-quarantine
   ```
   程式會先把原始錯誤列、原因碼及 SHA-256 留存在 `data_quality_quarantine`，再嘗試上游行情刷新。若可信來源提供同日期的有效列，該列會覆蓋有效行情表，原始檔狀態標記為 `source_replaced`。更新不到或仍不合法的資料，才會從有效行情表隔離；其狀態保持 `awaiting_source_refresh`。不會用平均值、前一日價格或其他猜測值補造行情。

   若要只看問題、不允許隔離，**不要執行**以上修復指令，只跑 `--audit`。

## 狀態解讀

- `ok`：本次檢查沒有已知重大本機資料品質警告；不代表策略能獲利。
- `stale`：行情資料過期。先更新行情，再把近期分析用於決策。
- `degraded`：某些資料源、分類或歷史覆蓋不完整。僅相關分析受限，不能將缺值解讀成零。
- `blocked`：存在關鍵結構/資料錯誤，先修復再使用相關功能。
- ETF 分類 `unknown`：不是非 ETF 的意思。只有明確、可追溯的官方證據才可標記 True/False。
- 集保持股 `missing`：沒有歷史資料；`baseline_only`：只有一個有效日期；`comparable`：至少兩個日期。缺資料不是持股變化 0%。

## 維護輸出

預設生成：
- `research/output/data_quality_report.json`
- `research/output/data_quality_report.md`
- `research/output/data_maintenance_last_run.json`

被隔離的原始 OHLCV 記錄保存在 `data/tqai.db` 的 `data_quality_quarantine`。若日後有經核對的更正值，可透過 `DataMaintenanceEngine.restore_quarantined_row()` 提交修正值；該函式會再次檢查 OHLCV、要求代碼與日期相符，並拒絕將舊錯誤值直接還原。

## 網頁與命令列

- 網頁操作：左側導覽 → **🧰 資料修復中心**。每個同步/修復需手動點擊，不會在首頁載入時自動連線或修改資料。
- Windows 菜單：雙擊 **資料維護工具.bat**。
- 命令列：使用專案虛擬環境的 Python，從專案根目錄執行上述命令。

外部同步需要使用者電腦可連線到官方資料源。同步失敗時保留既有成功資料/名錄，且會記錄錯誤訊息與最後成功時間。
