# TQAI v2.9.75

- app.py 拆分第七步：個股分析渲染（最大工作區，原 app.py 約 1,630 行）
  抽至 `engines/ui_stock_workspace.py`（LOGIC_VERSION=75，熱重載守衛，
  依賴以 deps dict 注入），app.py 4,174→2,554 行，行為不變。
- 個股頁載入效能與快取：RS/相對成交量宇宙（24 檔逐檔讀取）、大盤
  基準、籌碼報告、基本面報告改 `cache_data` 10 分鐘，快取鍵含代碼
  與 DB 簽章（mtime/size），同步寫入後自動失效，舊數字不冒充新資料；
  頁面互動 rerun 不再重抓外部資料。
