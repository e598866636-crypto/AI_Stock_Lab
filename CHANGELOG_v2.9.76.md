# TQAI v2.9.76

- 儀表板與程式名稱／口徑同步檢查文件
  `docs/DASHBOARD_PROGRAM_SYNC_v2.9.76.md`：名稱對照、口徑對照
  （法人連續買賣超累積天數、PC ratio 未平倉、期貨換算、散戶推估、
  類股分組、名稱修正表、資料日期）與同步檢查清單。
- 回測成本與漲跌停未成交假設強化：`assume_limit_lock_unfilled`
  預設開啟，一字漲停買單／一字跌停賣單（含 ATR 出場）假設當日
  未成交並記錄 `unfilled_trades`，訊號取消、次日條件成立才重觸發；
  summary 新增 `cost_breakdown`（費率/證交稅/滑價/成本拖累）與
  `execution_assumptions` 明示近似判斷限制。
- 因子 IC 非重疊樣本與多重檢定標示：`research/factor_ic.py`
  新增非重疊 IC（每 horizon 日取一日）、IC t 檢定、
  Bonferroni 與 BH-FDR 校正標示，輸出同時列重疊/非重疊 IC。
