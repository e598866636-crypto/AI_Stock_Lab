# CHANGELOG — TQAI Pro Enterprise v2.9.26

1. **research/factor_ic.py**：因子 IC 定期檢查工具，逐日橫截面 rank IC 報告
   ai_score／trend_score 與組成因子對未來 5/20 日報酬。
2. **engines/trend_score.py**：趨勢狀態影子分數，只用中期趨勢因子
   （站上季線/月線、60 日動能、季線乖離），與 ai_score 並行觀察，
   不取代、不產生買賣訊號；權重未經樣本外驗證。
3. 因子 IC 報告存 docs/FACTOR_IC_2026-12-16.md。
