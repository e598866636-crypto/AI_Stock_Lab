# CHANGELOG — TQAI Pro Enterprise v2.9.29

依研究結論自動修改：
1. **分數改名**：介面「AI Score」改為「趨勢狀態分數」（內部 ai_score 不變），
   因子 IC 研究顯示短期預測力近零，避免買賣暗示。
2. **冷啟動種子名錄**：data/seed_stock_directory.csv（官方 ISIN 快照 2,733 筆），
   DB 名錄為空時自動載入，雲端重啟不再 BLOCKED；行情仍需同步補齊。
