# TQAI v2.9.79

一次合併多項（只推送一次、單一 PR），基礎 v2.9.78（PR #55）：

1. **MOPS 連結 Markdown 閉合修正**：雲端驗證發現個股基本面區
   MOPS 裸網址緊貼全形括號說明，autolink 把後續中文併入 href
   （`.../index%EF%BC%88...` 壞連結）。改為閉合 Markdown 連結
   `[公開資訊觀測站](https://mopsov.twse.com.tw/mops/web/index)`，
   說明移至連結外；事件研究同類寫法一併修正，docstring 裸網址
   以 `<>` 包覆。新增連結格式測試：全程式 UI 原始碼 Markdown
   連結 href 不含中文/全形括號、連結正確閉合、裸網址不得緊貼
   全形標點。
2. **TPEx 注意/處置端點逾時重試與缺項原因**：雲端曾顯示
   TPEx注意 HTTPError、TPEx處置 ReadTimeout。抓取改帶 Referer
   （TPEx/TWSE 各自）、連線/讀取分開逾時 `(5, 20)` 秒、失敗固定
   間隔 1 秒重試一次；兩次皆失敗才標缺項，原因明示端點 URL 與
   錯誤類型，不編造。新增單元測試（mock 逾時後成功、兩次失敗
   標缺項含端點與錯誤類型、Referer/逾時參數）。
3. **app.py 拆分第十步**：長期複利研究（實驗）渲染抽至
   `engines/ui_compound_workspace.py`（LOGIC_VERSION=79、
   `_ensure_fresh_module` 熱重載守衛、deps 注入 render_bagger_lab），
   行為不變，smoke 覆蓋 11 工作區。
4. **儀表板名稱同步文件更新**：`docs/DASHBOARD_PROGRAM_SYNC_v2.9.76.md`
   內容更新至 v2.9.79 現況（11 工作區、籌碼中心三頁籤、專業名稱、
   MOPS/MoneyDJ 公佈欄、EPS TTM/YTD 雙欄口徑、注意/處置缺項原因），
   檔名保留以免既有引用失效，文件內標明版號。
5. 文件與版本同步至 v2.9.79（VERSION.txt、APP_VERSION、README、
   替換說明）。
