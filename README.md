# TQAI Pro Enterprise — AI Stock Lab

台股研究與決策輔助工具（Streamlit）。整合個股行情、籌碼、突破事件與
樣本外研究流程，強調資料新鮮度、資料品質與決策可追溯性。

> 狀態（2026-12-14）：本 repo 為整合正本。v2.9.13 的 `app.py` 與文件已在此，
> `engines/`、`research/`、`tests/` 的最新版模組尚待補齊，補齊前 clone 後
> 可能無法完整啟動。舊版完整樹在封存 repo `15`，`16` 為重複副本。
> 詳見整合計畫文件。

## 資料狀態提醒

- 內含行情資料曾停在 2026-07-31，使用前請先更新行情與股票名錄，
  不要以過期資料做方向性結論。程式內建逐標的行情新鮮度閘門，
  過期或未收盤時共識保留為 WATCH。
- 股票名錄來源為證交所 ISIN（上市/上櫃/興櫃，含 ETF）。
- 行情來源為 yfinance（上市 `.TW`、上櫃 `.TWO`）；興櫃覆蓋率低。

## 安裝

需求：Python 3.11 以上（請依本機驗證結果調整）。

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## 啟動

```bash
streamlit run app.py
```

## 測試

```bash
python -m pytest -q
```

原 v2.9.13 報告記錄 89 項測試通過（程式邏輯與合成資料），
不代表預測績效或獲利能力已獲證明。

## 目錄結構（目標）

```text
app.py              Streamlit 主程式
engines/            資料、決策、籌碼、突破等引擎
research/           事件清單、前瞻報酬、樣本外驗證
tests/              測試（含 golden regression，待補凍結輸入）
scripts/            名錄與行情檢查工具
data/               本地資料庫（不進版控）
```

## 注意事項

- 不要把 `data/*.db`、金鑰或 `.env` 提交到 repo。
- 研究結論需考量多重比較、交易成本與樣本外驗證，勿直接視為投資建議。
