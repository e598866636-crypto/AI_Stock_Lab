# TQAI v2.9.69

殘留問題收斂（v2.9.67 解析報告）：

- 條件篩選排序改趨勢強度指數為預設：scanner pipeline 補算 trend_score
  並輸出「趨勢強度指數」欄（先前排序鍵指向不存在欄位）；排行排序鍵可
  切換實驗評分（ai_score，未驗證，短線 IC 接近零）供研究對照；
  假突破警示/三項一致性文案同步，表格欄位補趨勢強度指數。
- Breakout 七層評分實際滿分明示：產業題材（20）與基本面3新2益（15）
  未評時以 None 表示（不再以 0 分冒充已評），回傳 effective_max_score
  （未評時 65）、unscored_layers、占實際滿分百分比；個股頁總分改
  「總分（實際滿分）x / 65」並註明設計滿分 100 與未評層。
- 引擎雙軌收斂第一步：新增 engines/streak_core.py 共用連續天數核心，
  chip_flow（僅上市）與 streak_stats（上市＋上櫃）共用同一定義，
  分工口徑明示；T86（institutional 唯一解析）與 PC ratio
  （chip_report 單一來源）維持既有收斂；名稱雙軌收斂：NameEngine
  get_name 補官方名錄（DB/種子 CSV）fallback，修正表仍優先。
- app.py 拆分第二步：新聞監測（自選股）工作區渲染抽至
  engines/ui_news_workspace.py，行為不變，smoke 覆蓋。
- LOGIC_VERSION 提升至 69，防雲端熱重載沿用舊模組。
