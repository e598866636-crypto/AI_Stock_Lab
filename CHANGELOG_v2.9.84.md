# CHANGELOG v2.9.84（2026-12-28）

儀表板卡部分缺項呈現：TPEx 失敗時上市漲跌家數/成交 Top/類股先呈現
並標「僅上市（上櫃缺項）」，上櫃缺項分列；日期不一致時同理分列。
法人 Top10 當日明細缺項改往回找最近可得交易日（假日跳過）並標
日期與「最近可得日（非當日）」。全站副標（ENTERPRISE/DATA
MANAGEMENT/DATA HEALTH & REPAIR/AUTOMATED DATA PIPELINE）統一
APP_VERSION 單一來源，不再各自標舊版號。

- v2.9.84：儀表板三卡 TPEx 缺項時直接呈現上市數字標僅上市（熱重載守衛門檻修正、快取鍵含版本）；法人明細缺項日期標缺項／未公布。
