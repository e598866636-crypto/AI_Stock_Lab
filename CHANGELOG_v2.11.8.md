# CHANGELOG v2.11.8

- 修雲端熱重載未生效：operation_desk 加 LOGIC_VERSION=118，策略工作區守衛 reload（原無守衛 from-import 沿用舊模組，近漲停/流動性過濾未生效）。
- 排行/策略 st.cache_data 快取鍵加入 LOGIC_VERSION，舊榜結果（8084 距壓力880%）不再沿用；各榜 LOGIC 118、策略 UI 96、app 守衛同步。
