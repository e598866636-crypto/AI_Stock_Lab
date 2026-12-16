# TQAI Pro v2.9.18｜自動資料調取操作手冊

## 一、會自動調取哪些資料？

| 資料類型 | 來源與頻率 | 更新方式 | 注意事項 |
|---|---|---|---|
| 股票名錄 | TWSE ISIN 官方名錄；每日檢查 | 上市、上櫃、興櫃名錄驗證後原子更新 | 名錄失敗時保留舊名錄，不以空資料覆蓋 |
| ETF 身分 | 官方證券種類欄位；每日檢查／失敗重試 | 只存官方明確分類；無法確認仍為未知 | 名錄更新不等於所有 ETF 都已分類 |
| 個股歷史日 K | `yfinance` 日線 | 缺行情或較舊的股票優先；其餘輪替更新 | 不是交易所即時報價；每日只處理設定的上限 |
| 加權指數歷史日 K | `yfinance` `^TWII` | 每次自動同步執行增量更新 | 來源日期與市場交易日可能存在落差 |
| 集保持股快照 | TDCC 公開資料 | 預設成功後 6 天內不重抓，到期才更新 | 週資料而非即時；第一次同步只是建立本地歷史基準 |
| 總經代理 | `yfinance` 指數／商品代理 | 成功後 6 小時內跳過 | 部分指標可能失敗；結果會按來源分開記錄 |
| 追蹤股新聞 | Google News RSS | 成功後 12 小時內跳過，每次輪替最多 20 檔（可設定） | RSS 內容和可用性由上游服務決定 |
| 事件 ETF 回填 | 本地事件資料＋既有官方證據 | 每次流程執行 | 沒有可核實證據的代碼仍顯示未知 |

## 二、第一次安裝

在專案根目錄（應有 `app.py`、`requirements.txt` 和 `engines` 資料夾）開啟 PowerShell：

```powershell
python --version
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

若已建立 `.venv`，不要重建，直接安裝依賴即可。

## 三、先做不連網的設定預覽

```powershell
.\.venv\Scripts\python.exe -m research.auto_data_sync --dry-run --project-root "$PWD" --universe directory
```

Dry-run 只檢查本地股票池與設定，不會向行情、名錄、TDCC、新聞來源發出同步請求；它仍會新增一筆執行紀錄與報告檔。

## 四、手動執行一次自動資料更新

可以雙擊 `立即執行自動資料更新.bat`，也可在專案根目錄執行：

```powershell
.\.venv\Scripts\python.exe -m research.auto_data_sync --profile daily --universe directory --max-tickers 300 --batch-size 20 --batch-pause 0.5 --project-root "$PWD"
```

- `--max-tickers 300`：每次最多處理 300 檔，不是一次下載全市場所有股票。
- `--batch-size 20`：每批最多 20 檔。
- `--batch-pause 0.5`：各批次間暫停半秒，降低來源壓力。
- `--universe directory`：上市／上櫃全市場輪替；自選股有獨立優先額度。
- `--universe watchlist`：只更新自選清單；`cached`：更新本機已有行情代碼。
- `--profile full --max-tickers 500`：更大批次；不代表會在一次執行中更新全市場。
- `--force`：強制重抓名錄、總經快照和 TDCC 集保持股，不代表跳過資料驗證。
- `--skip-news`、`--skip-shareholding` 等參數可關閉單一資料源。

程式只保留已驗證的有效行情，不會用平均值或推測價格填補來源缺漏。

## 五、安裝工作日自動排程

建議先手動同步一次並檢查結果。確認依賴與資料路徑正常後：

1. 雙擊 `安裝自動資料更新排程.bat`；若系統政策不允許，請用 PowerShell 在專案根目錄執行：

   ```powershell
   Set-ExecutionPolicy -Scope Process Bypass
   .\安裝每日自動資料更新排程.ps1
   ```

2. 排程名稱：`TQAI-Pro-AutoDataSync`。
3. 預設時間：週一至週五 19:15（依 Windows 本機時區）。
4. 預設每次最多 300 檔、每批 20 檔、間隔 0.5 秒，追蹤新聞最多 20 檔。
5. 電腦需開機；排程採目前使用者互動登入模式，因此使用者必須登入。已設定電腦恢復可用時補跑，但不會在關機時執行。

手動觸發及檢查：

```powershell
Start-ScheduledTask -TaskName 'TQAI-Pro-AutoDataSync'
Get-ScheduledTaskInfo -TaskName 'TQAI-Pro-AutoDataSync'
```

要移除排程，雙擊 `移除自動資料更新排程.bat`，或執行 `移除每日自動資料更新排程.ps1`。

## 六、怎樣判斷有沒有成功？

看以下三個位置：

1. 網頁工作區「自動資料更新」：看總狀態、各來源狀態、更新數、缺漏／過期補更新數、最新日期與最近紀錄。
2. `research/output/auto_data_sync_last_run.json`：本次完整結構化結果。
3. `research/output/auto_data_sync.log`：每次執行追加一筆 JSON，可追溯排程何時執行與失敗原因。

排程程式的結束碼：

- `0`：流程完成，且沒有被列入 `errors` 的來源失敗。
- `1`：整個流程發生致命錯誤。
- `2`：至少一個資料來源失敗／部分同步，請檢查 JSON 報告與日誌。
- `3`：已有另一個同步工作執行中，避免重複工作。

Data Quality 仍可能回報 `STALE`／`DEGRADED`，即使外部下載本身成功。例如股票池很大、尚未輪替到所有代碼、ETF 分類證據不足或研究檔案仍有問題；需依 `data_quality.issues` 判斷原因。

## 七、同步覆蓋量估算

每個工作日最多處理 300 檔時，若上市／上櫃股票池約 2,000 檔，單輪理論上需約 7 個工作日；若遇到限流、空資料、休市、代碼失效或網路中斷，時間會更長。引擎會優先處理缺少資料或最新日 K 超過 4 個曆日的代碼，並讓其餘代碼持續輪替，但任何失敗代碼都可能繼續保持過期狀態，直到來源恢復。

## 八、來源與使用限制

- 上市／上櫃／興櫃名錄及證券種類來自 TWSE ISIN 公開頁面；官方證券分類資料暫時不可用時，ETF 身分維持未知。
- 集保持股快照來自 TDCC 公開資料，通常每週更新，不能當作當日即時法人籌碼。
- 個股／指數／總經日線透過 `yfinance`；這是第三方資料存取介面，可能延遲、缺漏或被限流，不等同於交易所官方即時行情。
- 新聞來自 Google News RSS，標題、來源及可用性由上游服務控制。
- 自動同步不會下單，也不保證模型預測或投資報酬。
- 初次集保持股同步只建立本地歷史快照；要比較變化，至少須有兩個不同來源日期。
