# TQAI v2.9.74

- app.py 拆分第六步：Anna 策略候選渲染抽至 `engines/ui_strategy_workspace.py`
  （LOGIC_VERSION=74，熱重載守衛），行為不變。
- 策略候選驗證紀錄自動化（`engines/pick_validation.py`）：固定錨點
  （錨點價/來源/時間/參考停損目標不改寫）、事後檢查表（先觸及目標或
  停損，同根雙觸保守計停損）、勝率彙總一律標示未驗證/樣本不足，
  可下載 Markdown 紀錄。
- README 更新至 11 工作區專業名稱與現況（種子 50 檔至 2026-12-24）。
