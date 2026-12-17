# CHANGELOG — TQAI Pro Enterprise v2.9.42
- 趨勢交集榜排除 ETF（含槓桿/反向）：scan_cached_strength 預設 exclude_etf=True，優先用名錄官方 is_etf、缺漏時以 00 開頭代碼慣例補判，只留個股。
- 排行榜頁說明同步標明已排除 ETF。
- 驗證：174 項測試通過、黃金回歸 PASS；本機快取實跑交集榜剩 22 檔個股、無 00 開頭 ETF。
