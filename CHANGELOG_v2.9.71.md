# TQAI v2.9.71 — 資料地基強化

1. 集保股權分散歷史變化：新增 engines/shareholding_history.py；
   籌碼分析大戶 Top 顯示已累積快照期數與前期變化（pp），個股頁
   顯示較前期／較 4 期前變化；僅單一快照時明示只能看水準。
   歷史由逐週同步自動累積（TDCC 僅提供最新一週）。
2. 種子資料擴充：封裝 DB 25 檔（至 2026-12-16）擴至 50 檔
   （至 2026-12-24，29,351 列，DB 約 5.0MB）；新增 tools/expand_seed.py
   （dry-run 預設、備份、假日曆剔除颱風休市假列）。全市場封裝需
   約 270MB 不可行，仍靠程式自動同步；種子僅為冷啟動樣本。
3. 趨勢強度指數 OOS 季度檢查：research.trend_score_oos 新增
   --check-schedule 與 quarterly_schedule（cutoff 2026-12-17，
   目前 OOS 6 個交易日，樣本不足僅累積，首次判讀約 2027-03）；
   文件 docs/TREND_SCORE_OOS_VALIDATION.md 更新排程入口。
4. app.py 拆分第三步：總經監測工作區抽至 engines/ui_macro_workspace.py。
