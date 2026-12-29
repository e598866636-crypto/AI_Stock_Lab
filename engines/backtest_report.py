"""engines/backtest_report.py — 回測報告五卡（v2.9.96）。

概念吸收自 FinLab/XQ 公開回測報告呈現方式，原創實作：把
BacktestEngine.run_backtest 的 summary 整理成五張卡——
①報酬 ②風險 ③交易品質 ④成本與執行假設 ⑤可信度警示。
純函數、不重算回測；缺欄位明示「資料不足」，不以 0 冒充。
樣本內回測警示恆在第五卡，不因報酬好看而隱藏。
"""

LOGIC_VERSION = 96


def _fmt(v, suffix="", dec=2):
    if v is None:
        return "資料不足"
    try:
        return f"{float(v):,.{dec}f}{suffix}"
    except (TypeError, ValueError):
        return "資料不足"


def build_report_cards(report: dict) -> list:
    """回傳 [{title, items:[(標籤, 值)], note}] 五卡。"""
    r = report or {}
    trades = r.get("total_trades")
    cost = r.get("cost_breakdown") or {}
    liq = r.get("liquidity_realism") or {}
    exits = r.get("exit_breakdown") or {}

    credibility = []
    if trades is None:
        credibility.append("交易筆數缺失，統計量可信度無法判斷")
    elif trades < 10:
        credibility.append(f"交易僅 {trades} 筆（<10），勝率/Sharpe 等統計量不可靠")
    elif trades < 30:
        credibility.append(f"交易 {trades} 筆（<30），結論僅供參考、未達驗證門檻")
    else:
        credibility.append(f"交易 {trades} 筆，樣本量較足但仍為樣本內結果")
    credibility.append("樣本內回測：門檻與顯示邏輯相同，不構成樣本外驗證")
    if r.get("open_position"):
        credibility.append("期末仍有未平倉部位，未實現損益未計入已實現統計")

    return [
        {"title": "① 報酬", "items": [
            ("策略總報酬率", _fmt(r.get("total_return"), "%")),
            ("CAGR 年化", _fmt(r.get("cagr_pct"), "%")),
            ("期末權益", _fmt(r.get("final_equity"), " 元", 0)),
            ("未實現損益（未平倉）", _fmt(r.get("unrealized_net_return_pct"), "%")),
        ], "note": "淨報酬已扣手續費/證交稅；滑價反映於成交價。"},
        {"title": "② 風險", "items": [
            ("最大回撤 MDD", _fmt(r.get("max_drawdown"), "%")),
            ("Sharpe", _fmt(r.get("sharpe_ratio"))),
            ("Sortino", _fmt(r.get("sortino_ratio"))),
        ], "note": "Sharpe/Sortino 無風險利率簡化為 0。"},
        {"title": "③ 交易品質", "items": [
            ("交易筆數", "資料不足" if trades is None else str(trades)),
            ("勝率", _fmt(r.get("win_rate"), "%", 1)),
            ("平均獲利", _fmt(r.get("avg_win_pct"), "%")),
            ("平均虧損", _fmt(r.get("avg_loss_pct"), "%")),
            ("期望值/筆", _fmt(r.get("expectancy_pct"), "%")),
            ("Profit Factor", _fmt(r.get("profit_factor"))),
            ("出場分布", " / ".join(f"{k} {v}" for k, v in exits.items())
             if exits else "資料不足"),
        ], "note": "期望值與 Profit Factor 採淨損益口徑。"},
        {"title": "④ 成本與執行假設", "items": [
            ("總交易成本", _fmt(r.get("total_fees_paid"), " 元", 0)),
            ("成本拖累/初始資金", _fmt(cost.get("cost_drag_pct_of_initial"), "%", 3)),
            ("買/賣手續費", f"{_fmt(cost.get('buy_fee_pct'), '%', 4)} / "
                            f"{_fmt(cost.get('sell_fee_pct'), '%', 4)}"),
            ("證交稅", _fmt(cost.get("sell_tax_pct"), "%", 3)),
            ("滑價", _fmt(cost.get("slippage_bps"), " bps", 1)),
            ("漲跌停未成交筆數", "資料不足" if r.get("unfilled_count") is None
             else str(r.get("unfilled_count"))),
            ("平均參與率", _fmt(liq.get("avg_participation_pct"), "%")
             if liq.get("checked") else "未檢查（缺量或無買進）"),
        ], "note": cost.get("note", "成本口徑見回測引擎說明。")},
        {"title": "⑤ 可信度警示", "items": [
            (f"警示{i+1}", t) for i, t in enumerate(credibility)
        ], "note": r.get("note", "")},
    ]
