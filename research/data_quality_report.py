# -*- coding: utf-8
"""Create a local TQAI data-health report without making network requests.

Run from project root:
    python -m research.data_quality_report
    python -m research.data_quality_report --strict
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import date

from engines.data_quality_engine import DataQualityEngine


def _markdown(report: dict) -> str:
    lines = [
        "# TQAI Pro 資料品質報告",
        "",
        f"- 產生時間：{report.get('generated_at')}",
        f"- 檢查日期：{report.get('as_of_date')}",
        f"- 整體狀態：**{str(report.get('status', 'unknown')).upper()}**",
        "",
        "## 行情資料",
    ]
    prices = report.get("prices", {})
    lines += [
        f"- 行情筆數：{prices.get('rows')}",
        f"- 股票／代碼數：{prices.get('tickers')}",
        f"- 日期範圍：{prices.get('first_date')} 至 {prices.get('latest_date')}",
        f"- 最新行情距檢查日：{prices.get('age_days')} 天",
        f"- 過期代碼數：{prices.get('stale_ticker_count')}",
        f"- 同步紀錄最新時間：{(prices.get('sync_metadata') or {}).get('latest_sync')}",
        f"- 每檔股票過期數：{prices.get('stale_ticker_count')}",
        f"- ticker/date 重複組數：{prices.get('duplicate_ticker_date_groups')}",
        f"- 必要欄位缺漏：{prices.get('missing_required_columns')}",
        "",
        "### OHLCV 完整性",
    ]
    quality = prices.get("ohlcv_quality", {})
    for label, key in [
        ("OHLC 核心欄位缺漏列數", "missing_core_ohlc_rows"),
        ("非正價格列數", "nonpositive_price_rows"),
        ("不可能 OHLC 組合列數", "impossible_ohlc_rows"),
        ("負成交量列數", "negative_volume_rows"),
        ("缺漏成交量列數", "missing_volume_rows"),
        ("零成交量列數（資訊項）", "zero_volume_rows"),
        ("盤中估計列數（資訊項）", "intraday_estimate_rows"),
        ("無效唯一列數（不等於原因數相加）", "invalid_unique_rows"),
    ]:
        lines.append(f"- {label}：{quality.get(key)}")
    lines.append(f"- 無效列原因計數（可能重疊）：{quality.get('invalid_reason_counts', {})}")
    for example in quality.get("invalid_examples", [])[:20]:
        lines.append(f"  - 範例 {example.get('ticker')} @ {example.get('date')}：{', '.join(example.get('reasons', []))}；值={example.get('values')}")
    directory = report.get("stock_directory", {})
    lines += [
        "",
        "## 股票名錄與 ETF 分類",
        f"- 筆數：{directory.get('rows')}",
        f"- 已建立：{directory.get('available')}",
        f"- 各市場筆數：{directory.get('market_counts')}",
        f"- ETF 分類狀態計數：{directory.get('etf_classification_counts')}",
        f"- 官方已分類且有 True/False 結果：{directory.get('official_etf_known_rows')}",
        f"- 分類未知／非官方推測筆數：{directory.get('etf_unknown_rows')}",
        f"- 名錄最近同步時間：{directory.get('last_updated')}",
        "",
        "## 集保持股歷史快照",
        f"- 狀態：{report.get('shareholding_history', {}).get('state')}",
        f"- 快照列數／代碼數／日期數：{report.get('shareholding_history', {}).get('rows')} / {report.get('shareholding_history', {}).get('codes')} / {report.get('shareholding_history', {}).get('snapshot_dates')}",
        f"- 日期範圍：{report.get('shareholding_history', {}).get('first_date')} 至 {report.get('shareholding_history', {}).get('latest_date')}",
        f"- 最新快照距檢查日：{report.get('shareholding_history', {}).get('age_days')} 天",
        "- 注意：只有至少兩個不同的有效報告日期，才可計算持股變化；無快照不等於變化為零。",
        "",
        "## OHLCV 隔離檔案",
        f"- 隔離原始記錄總數：{report.get('quarantine', {}).get('rows')}",
        f"- 狀態分布：{report.get('quarantine', {}).get('states')}",
        f"- 等待可信來源替換／人工修正：{report.get('quarantine', {}).get('awaiting_source_refresh')}",
        "- 隔離表只保留原始值與原因，不代表原始價格已被修復；手動還原必須提供通過 OHLCV 檢查的修正值。",
        "",
        "## 外部資料源同步狀態",
    ]
    sources = report.get("data_sources", {})
    if sources:
        for name, meta in sorted(sources.items()):
            lines.append(f"- {name}: status={meta.get('status')}; source_date={meta.get('source_data_date')}; records={meta.get('record_count')}; last_success={meta.get('last_success_at')}; message={meta.get('message')}")
    else:
        lines.append("- 尚無同步紀錄；可能尚未執行資料維護流程。")
    lines += ["", "## 突破事件研究資料"]
    events = report.get("research_events", {})
    for label, key in [
        ("CSV 原始筆數", "csv_rows_raw"),
        ("事件唯一鍵筆數", "event_rows_unique"),
        ("重複事件筆數", "duplicate_event_rows"),
        ("ETF 身分官方已驗證筆數", "etf_verified_rows"),
        ("ETF 身分官方驗證覆蓋率（%）", "etf_verified_coverage_pct"),
        ("ETF 身分未知／來源未驗證筆數", "etf_unknown_rows"),
        ("摘要與 CSV 一致", "summary_consistent"),
    ]:
        lines.append(f"- {label}：{events.get(key)}")
    journal = report.get("decision_journal", {})
    lines += [
        "",
        "## 決策 DNA 日誌",
        f"- 已建立：{journal.get('exists')}",
        f"- 完整性：{journal.get('integrity')}",
        f"- 驗證紀錄數：{journal.get('records_checked')}",
        f"- 驗證錯誤：{journal.get('error')}",
        "",
        "## 警示",
        "",
    ]
    if report.get("issues"):
        for item in report["issues"]:
            lines.append(f"- **{item.get('severity', 'info').upper()} · {item.get('code')}**：{item.get('message')}")
    else:
        lines.append("- 未發現資料品質警示。")
    lines += [
        "",
        "> 本報告是資料維護流程的診斷結果。資料源同步需明確執行；本機缺資料不等於市場值為零。官方名錄的當前分類也不一定等同於事件發生日的歷史分類；不具證據的 ETF 身分應保留未知。此報告不代表任何交易訊號具備預測能力。",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="離線檢查 TQAI 本機資料品質")
    parser.add_argument("--max-price-age-days", type=int, default=7,
                        help="行情過期警示門檻（曆日），預設 7")
    parser.add_argument("--strict", action="store_true",
                        help="有 stale/degraded/blocked 狀態時回傳非零 exit code")
    parser.add_argument("--output-dir", default=None, help="覆蓋報告輸出資料夾")
    args = parser.parse_args()
    if args.max_price_age_days < 0:
        parser.error("--max-price-age-days 必須 >= 0")

    report = DataQualityEngine.inspect(max_price_age_days=args.max_price_age_days)
    output_dir = args.output_dir or os.path.join(os.path.dirname(os.path.abspath(__file__)), "output")
    os.makedirs(output_dir, exist_ok=True)
    json_path = os.path.join(output_dir, "data_quality_report.json")
    md_path = os.path.join(output_dir, "data_quality_report.md")
    with open(json_path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2, default=str)
    os.replace(json_path + ".tmp", json_path)
    with open(md_path + ".tmp", "w", encoding="utf-8") as f:
        f.write(_markdown(report))
    os.replace(md_path + ".tmp", md_path)

    print(f"資料品質狀態：{report.get('status')}")
    print(f"JSON 報告：{json_path}")
    print(f"Markdown 報告：{md_path}")
    for message in DataQualityEngine.format_messages(report):
        print(f"- {message}")
    if args.strict and report.get("status") != "ok":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
