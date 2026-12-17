# TQAI 全檔功能審計 2026-12-17（49 個引擎）

## 核心保留（日常價值/證據明確）
data/db/directory/quality/auto_sync（資料管線）、indicator、kzone_chart、
institutional、chip/chip_flow、trend_score/trend_signals/signal_conditions、
scanner、industry、backtest（含成本模型）、seed_bootstrap

## 保留但降級標示（狀態描述、非訊號）
strategy（趨勢狀態分數短線 IC≈0.01）、decision/evidence（輔助判讀）、
momentum/rs_rating/stage/structure/pattern/divergence/breakout（型態描述，
未做 OOS 驗證）、canslim/fundamental（基本面框架）、macro/news/
seasonality/sector_rotation/market_regime（輔助資訊）、options（台指選擇權
輔助）、portfolio（持股管理）、stock_academy（教學內容）、etf（分類輔助）、
timeframe（多週期描述）、risk（風險揭露）、feature_provider/decision_audit
（研究基礎設施）

## 優化措施
- 趨勢交集掃描加 10 分鐘快取，避免每次互動重算全快取
- 導覽依使用頻率重排（v2.9.48）
- 不刪引擎：刪除收益低、破壞測試與管線風險高；以標示與排序降噪
- 後續驗證優先序：trend_score OOS 累積、型態引擎事件研究、
  分數權重只在 OOS 證據足夠時調整
