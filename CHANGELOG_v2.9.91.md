# TQAI v2.9.91

- 修雲端自動更新 AttributeError: int object has no attribute tzinfo：v2.9.90 將 lagging_count 插在 now 前，熱重載舊模組把落後檔數當時間。lagging_count 改關鍵字參數、now 恢復第三位置、taipei_now 與同步引擎對非 datetime 防禦、app 以 LOGIC_VERSION=91 守衛 reload auto_update。
- stale-first 補同步決策不變：落後檔以關鍵字傳入，502 檔規劃 2 輪。
