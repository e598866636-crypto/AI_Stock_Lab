# TQAI Pro Enterprise — AI Stock Lab

台股研究與決策輔助工具（Streamlit）。整合個股行情、籌碼、突破事件與
樣本外研究流程，強調資料新鮮度、資料品質與決策可追溯性。

> 狀態（2026-12-28）：本 repo 為整合正本，v2.9.73 完整程式（`engines/`、
> `research/`、`tests/`）已補齊。舊版完整樹在封存 repo `15`，`16` 為重複副本。
> 詳見整合計畫文件。

## 資料狀態提醒

- 完整替換 ZIP 內含行情資料已更新至 2026-12-16、股票名錄 2,733 列；
  之後使用前仍請先更新行情與股票名錄，
  不要以過期資料做方向性結論。程式內建逐標的行情新鮮度閘門，
  過期或未收盤時共識保留為 WATCH。
- 股票名錄來源為證交所 ISIN（上市/上櫃/興櫃，含 ETF）。
- 行情來源為 yfinance（上市 `.TW`、上櫃 `.TWO`）；興櫃覆蓋率低。

## 安裝

需求：Python 3.11 以上（**尚未實測**：目前只驗證過語法檢查，
3.11 的實際安裝與啟動待 CI / 本機驗證後確認）。
`requirements.txt` 的套件版本**尚未鎖定**，clone 後能否重現安裝
尚未證明，鎖版本前請勿假設每次安裝結果一致。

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

## 工作區（v2.9.73）
市場總覽／Anna 策略候選／個股分析／市場排行／籌碼中心（三頁籤：連續動能・盤後報告・法人連續買賣超）／條件篩選／總經監測／新聞監測／事件研究（實驗）／長期複利研究（實驗）／資料管理（兩頁籤：同步・品質診斷）。

## 注意事項

- 不要把 `data/*.db`、金鑰或 `.env` 提交到 repo。
- 研究結論需考量多重比較、交易成本與樣本外驗證，勿直接視為投資建議。
