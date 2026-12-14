# TQAI 正本整合計畫（以 GitHub 現有檔案為準）

日期：2026-12-14
正本選擇：`AI_Stock_Lab`（名稱正確、app.py 與文件為 v2.9.13 最新版）
封存對象：`16`（與 AI_Stock_Lab 內容相同，僅多 4 bytes README）、`15`（舊版完整樹，保留為歷史來源，不再開發）
無關專案：`support-tickets`（獨立 Streamlit 範本，不併入）

## 現況對照

| 項目 | AI_Stock_Lab / 16 | 15 |
|---|---|---|
| app.py | 159,193 bytes，SHA 相同，v2.9.13 | 154,564 bytes，舊版 |
| 文件 | CHANGELOG v2.9.11–v2.9.13、FINAL_REVIEW_REPORT、UPGRADE_NOTES | 僅 CHANGELOG v2.9.11 |
| engines/ | 缺 | 有，約 35 個引擎（含 data/db/decision/stock_directory） |
| research/ | 缺 | 有 event_inventory、phase_b、registry 與測試 |
| tests/ | 缺（根目錄有 2 個 test 檔） | 有 |
| data/、logs/ | 無 | 有 data/tqai.db（3.25 MB）、logs/，不應進版控 |
| README | AI_Stock_Lab 無；16 僅 4 bytes | 無 |
| .gitignore | 無 | 無 |

## 關鍵風險：不能直接複製舊引擎

UPGRADE_NOTES_2026-10-14 記載 v2.9.13 已修改：
- engines/decision_engine.py：行情新鮮度閘門、未來日期、未收盤 K 棒
- engines/data_quality_engine.py：逐檔過期、重複鍵、必要欄位檢查（15 的 engines 清單中未見此檔）
- research/data_quality_report.py、phase_b_forward_return.py（label_end_date）、
  phase_d_alpha_validation.py（purged OOS、FDR）、event_inventory.py（ETF 旗標解析）
- tests/ 與 research/test_*.py 新增測試、啟動/測試 .bat

這些新版檔案不在任何 GitHub repo 中。把 15 的舊引擎整批複製進 AI_Stock_Lab
會讓程式能 import，但會遺失 v2.9.13 修正，且 app.py 呼叫的新欄位
（market_data_date、market_data_freshness、market_data_trade_gate 等）
可能與舊引擎輸出不相容。

因此整合分兩階段，禁止一步到位覆蓋：

## 階段 A：先做不碰核心邏輯的整理（可立即 PR）

1. 在 AI_Stock_Lab 新增 README.md（本資料夾草稿）
2. 新增 .gitignore（排除 __pycache__、.venv、data/*.db、logs/、*.pyc、.env）
3. requirements.txt 鎖定相容版本範圍並註明 Python 版本（需在本機驗證後定版，
   不憑空寫死未測版本）
4. 新增 scripts/refresh_stock_directory.py 與 scripts/check_market_data.py
   （已實測：名錄 2733 筆，上市 1331/上櫃 1022/興櫃 380）
5. 新增 docs/CONSOLIDATION.md 記錄 15/16 封存決定與缺失模組清單
6. 在 16 與 15 的 README 標記封存、指向 AI_Stock_Lab（需使用者同意後才推）

## 階段 B：補齊核心模組（二選一）

路徑 B1（建議）：使用者上傳本機完整 v2.9.13 專案 ZIP，
以其 engines/research/tests 為準併入 AI_Stock_Lab，逐檔比對 SHA，
跑測試與 Streamlit 啟動驗證後開 PR。

路徑 B2（無完整 ZIP 時）：以 15 的 engines/research 為基底，
依 UPGRADE_NOTES 與 FINAL_REVIEW_REPORT 逐項重做 v2.9.12–v2.9.13 修正，
每項附測試；工作量大，且無法保證與原 v2.9.13 行為完全一致，
必須在 PR 描述中明示為重建版。

## 資料更新（與整合並行）

- 股票名錄：已完成實跑，2733 筆，CSV 已交付；寫入 tqai.db 前先備份。
- 行情：待使用者上傳 tqai.db，或以 15 的 data/tqai.db 為起點另行確認；
  目標更新至最近交易日 2026-12-11，逐檔驗證最新日期、STALE、未來日期、
  重複鍵、成交量缺漏，186 筆突破事件 ETF 身分用新名錄對照。
- Golden regression：缺 tests/golden/raw/*.parquet，需凍結輸入後才能建立。

## 驗收標準

- [ ] AI_Stock_Lab 為唯一開發正本，15/16 標記封存
- [ ] clone 後依 README 可安裝並啟動（或明確標示尚缺模組）
- [ ] 測試全過且數字可重現（原報告為 89 passed，需重新實測）
- [ ] stock_directory 非 0 列，行情不再 STALE
- [ ] repo 內無 __pycache__、logs、資料庫與金鑰
