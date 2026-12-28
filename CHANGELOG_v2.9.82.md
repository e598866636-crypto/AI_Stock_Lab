# v2.9.82
- 儀表板吸收：市場總覽新增儀表板式總覽卡（`engines/dashboard_overview.py`）——TWSE MI_INDEX＋TPEx 官方收盤表計算漲跌家數、成交金額排行 Top10、類股漲跌排行，T86＋TPEx 法人明細計算法人買賣超 Top10；普通股白名單排除 ETF/權證/興櫃，標資料日期與來源，上市/上櫃日期不一致不合併判讀，缺項明示不靜默消失（2026-12-28 儀表板該四區塊 payload 為空，程式官方補抓）。
- 籌碼中心盤後報告：歷史趨勢補齊儀表板四圖（外資期貨淨部位/小台散戶多空比/VIX/半導體資金占比，chip_daily_history payload，缺欄位斷點＋有效筆數＋累積中明示）與近10日歷史表；類股資金占比加較前5日平均 pp（歷史不足明示缺項）；散戶推估公式與類股分組差異 caption 明示。
- 自選清單與每日筆記（市場總覽區塊，`engines/ui_watchlist_notes.py`）：沿用 watchlist_status 加 daily_notes 表，可搜尋/新增/編輯/刪除與每日筆記存刪，JSON 下載備份；明示 Streamlit Cloud 檔案系統不持久、重啟可能遺失。儀表板自選 2464/筆記 0 筆不自動匯入。
- 文件：`docs/DASHBOARD_ABSORPTION_v2.9.82.md` 儀表板吸收對照表（實查快照、逐項對照、口徑：法人排ETF/PC未平倉/散戶推估/類股分組差異）。
