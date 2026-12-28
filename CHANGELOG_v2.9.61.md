# TQAI v2.9.61

評分收斂＋工作區整理＋app.py 拆分第一步＋trend_score OOS 流程
（2026-12-28 總程式功能解析 Top3–Top5 與合併建議）：

## 評分收斂（個股深度分析）
- 頁首與證據區預設只突出 trend_score 趨勢狀態＋證據清單＋14 技術條件
  （最新一日成立狀態直接顯示於證據區下方）。
- 五套 100 分評分（ai_score／選股大師五維／Breakout 七層／CAN SLIM／
  飆股動能 momentum）收進兩個「🧪 實驗評分（未驗證）」expander，
  附重疊與未驗證警告；引擎與計算不刪除。

## 工作區整理
- 「📡 全台股掃描」改名「📡 自訂清單掃描」，明示預設觀察名單 24 檔、非全市場。
- 籌碼戰情室法人連續榜改導向「🔁 連買連賣統計」（上市＋上櫃、40 日），
  保留融資融券／借券／Chip Score 獨有內容，避免僅上市口徑重複。
- 操作總覽新增「📰 自選股新聞」入口區塊，新聞中心功能保留可達。

## app.py 拆分第一步（低風險）
- 個股頁純顯示/格式化輔助抽至 `engines/ui_format_helpers.py`
  （format_metric_value／format_stars／trend_state_label／實驗評分警告文案），
  行為不變並加單元測試；主分支結構未大拆，避免分支截斷類事故。

## trend_score OOS 驗證
- 新增 `research/trend_score_oos.py` 季度驗證入口（cutoff 2026-12-17，
  重疊＋非重疊 rank IC、JSON 輸出）與 `docs/TREND_SCORE_OOS_VALIDATION.md`
  （基準 IC 與判讀門檻）。排程另行設定。
