# v2.9.73
- app.py 拆分第五步：市場排行渲染（趨勢條件交集、產業地圖／產業資金熱力圖、三大法人單日排行）抽至 engines/ui_ranking_workspace.py，行為不變；app.py 以 _ensure_fresh_module／LOGIC_VERSION=73 熱重載守衛載入，避免雲端 ImportError。市場總覽模組同步加守衛並升 LOGIC_VERSION=73。
- 全站舊工作區名稱映射檢查：顯示文字統一新名（市場總覽／Anna 策略候選／個股分析／市場排行／籌碼中心三頁籤：連續動能・盤後報告・法人連續買賣超／條件篩選／總經監測／新聞監測／事件研究（實驗）／長期複利研究（實驗）／資料管理兩頁籤：同步・品質診斷）；導航值與舊目標映射保留，既有按鈕全部可達。歷史 CHANGELOG／審計文件保留舊名。
- 效能：籌碼中心三頁籤切換快取——盤後報告 cache_data 30 分鐘、籌碼日報 cache_data 30 分鐘（結果保留於 session）、大戶持股快照 cache_data 10 分鐘、法人連續買賣超摘要 cache_data 5 分鐘（快取鍵含資料庫 mtime/size，同步寫入自動失效）、連續動能結果 session 快取；條件（回溯天數／前 N 名／使用快取、排行前 N 名、法人別／天數篩選／排序）變更時顯示「條件已變更」提示，舊數字不冒充新條件；各頁籤加 spinner 載入提示。
- 無障礙／手機版面：按鈕、頁籤、radio/checkbox、輸入框最小觸控高度 44px；表格與頁籤列橫向捲動；焦點框可見（focus-visible）；深色底次要文字對比提升；prefers-reduced-motion 停用動態；720px 以下版面收斂（標題、卡片、指標、版本 pill 不再隱藏）；籌碼中心／資料管理頁籤 radio 改可見標籤。
- 版本號全站 v2.9.73（含 VERSION.txt、版本 pill、測試斷言）。
