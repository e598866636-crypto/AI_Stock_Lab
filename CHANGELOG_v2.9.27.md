# CHANGELOG — TQAI Pro Enterprise v2.9.27

雲端 Streamlit 首次自動同步實測發現的三個問題修正：

1. **名錄灌水**：ISIN 頁面未依區段過濾，權證等被寫進名錄（57,947 筆）。
   現依區段保留股票/ETF/受益證券/存託憑證，實測上市 1,332、上櫃 1,022、
   興櫃 379；區段本身作為官方 ETF 分類證據。
2. **加權指數落後一天**：yfinance ^TWII 少最新完成日，新增 Yahoo chart API
   備援補齊（最新日收盤取 meta.regularMarketPrice）。
3. **事件回填報錯**：尚無事件 CSV 時改為 skipped，不再整體標記 error。
