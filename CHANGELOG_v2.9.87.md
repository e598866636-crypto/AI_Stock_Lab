# TQAI v2.9.87 — 外部檢視吸收
1. 董監持股 db_path 未定義 NameError 修復（預設快取路徑），實查 2330 成功。
2. 發佈包不含正式 data/tqai.db，改 data/tqai_seed.db（已清交易日誌/觀察清單/筆記/快取），首次啟動建立、已存在不覆寫。
3. 回測滑價預設 5bps；證交稅個股 0.3%/股票型ETF 0.1%（instrument_type，UI 依代碼自動）。
4. 訊號追蹤帳本 signal_ledger：每日凍結不覆寫、5/20 交易日對帳。
5. 每日籌碼/集保快照排程入口 scripts/daily_snapshot.py。
6. CI 加 ruff F821；news 改 defusedxml；DB 路徑集中 engines/config.py。
7. 抓資料/快取解析例外收窄並記錄（chip/seed/snapshot）。
8. automation/ 核查說明（非打包漏件）。
量化：docs/RESEARCH_PLAN_signal_validation.md（150檔含下市/purged walk-forward/基準），未加新評分。
