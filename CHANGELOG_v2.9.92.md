# TQAI v2.9.92

- 修補同步未打中落後檔：輪替佇列把「缺資料新檔」與「既有落後檔」同列 stale 且依目錄游標序，300 名額被缺資料新檔吃掉；自動更新達 850 檔＋最新日達標即停，未檢查落後檔數。
- `engines/auto_data_sync_engine.py` 新增 `_queue_sort_key`：既有落後檔依最新日K升序（最舊優先），其次缺資料新檔，最後新鮮檔；rotations 新增 `lagging_existing_count`／`missing_count`／`lagging_selected`／`selected_oldest_latest_date`。
- `engines/official_close_backfill.py` 新增 `fetch_and_backfill_official(day, db_path, session)`（LOGIC_VERSION=92）：抓 TWSE MI_INDEX／TPEx 官方收盤表 OHLCV 補應有收盤日缺K，只補缺日不覆寫，日期不符或來源失敗分列 missing_reasons。
- `app.py` 自動更新串接官方補K（熱重載守衛 min_logic_version=92），補K與每輪同步都回報「落後檔數 X → Y」；停止條件新增落後檔數須為 0。
- 新增 `tests/test_v2992_lagging_queue.py`（最舊優先、名額全打落後檔、官方補K缺項明示、app 每輪回報）。
