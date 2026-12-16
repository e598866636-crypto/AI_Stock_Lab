# -*- coding: utf-8
"""TQAI data-maintenance CLI.

Safe default: audit only. Network syncs and invalid-row quarantine require explicit
flags. Unknown ETF status remains unknown; no financial values are inferred.

Examples (run from project root):
  python -m research.data_maintenance --audit
  python -m research.data_maintenance --refresh-directory --backfill-event-etf
  python -m research.data_maintenance --sync-shareholding
  python -m research.data_maintenance --repair-invalid-ohlcv --confirm-quarantine
"""
from __future__ import annotations

import argparse
import json
import os
from typing import Any

from engines.data_quality_engine import DataQualityEngine
from engines.data_maintenance_engine import DataMaintenanceEngine
from engines.db_engine import DatabaseEngine
from engines.stock_directory_engine import StockDirectoryEngine
from engines.chip_engine import ChipEngine
from research.event_inventory import backfill_event_etf_classification
from research.data_quality_report import _markdown


def _write_report(report: dict[str, Any], output_dir: str) -> tuple[str, str]:
    os.makedirs(output_dir, exist_ok=True)
    json_path = os.path.join(output_dir, "data_quality_report.json")
    md_path = os.path.join(output_dir, "data_quality_report.md")
    for path, content in ((json_path, json.dumps(report, ensure_ascii=False, indent=2, default=str)),
                          (md_path, _markdown(report))):
        temp = path + ".tmp"
        with open(temp, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.replace(temp, path)
    return json_path, md_path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="TQAI 資料診斷、同步與可追溯修復工具")
    parser.add_argument("--db-path", default=None, help="指定 SQLite 路徑；預設使用 data/tqai.db")
    parser.add_argument("--output-dir", default=None, help="報告輸出資料夾")
    parser.add_argument("--max-price-age-days", type=int, default=7, help="行情過期門檻（曆日）")
    parser.add_argument("--audit", action="store_true", help="只檢查資料，不修改任何業務資料（預設行為）")
    parser.add_argument("--refresh-directory", action="store_true", help="同步官方上市/上櫃/興櫃名錄")
    parser.add_argument("--sync-shareholding", action="store_true", help="同步 TDCC 最新全市場集保持股快照")
    parser.add_argument("--backfill-event-etf", action="store_true", help="使用已核實官方名錄補回事件 ETF 身分")
    parser.add_argument("--repair-invalid-ohlcv", action="store_true", help="先嘗試來源重抓，無法修復者移入可追溯隔離表")
    parser.add_argument("--confirm-quarantine", action="store_true", help="明確確認：未能由來源修復的無效行情會從有效表移出並存入隔離表")
    parser.add_argument("--no-source-refresh", action="store_true", help="修復 OHLCV 時不嘗試網路重抓，直接隔離無效列")
    args = parser.parse_args(argv)
    if args.max_price_age_days < 0:
        parser.error("--max-price-age-days 必須 >= 0")
    if args.repair_invalid_ohlcv and not args.confirm_quarantine:
        parser.error("執行 --repair-invalid-ohlcv 必須同時加入 --confirm-quarantine；預設只審核、不移動資料")
    if args.no_source_refresh and not args.repair_invalid_ohlcv:
        parser.error("--no-source-refresh 只能與 --repair-invalid-ohlcv 一起使用")

    result: dict[str, Any] = {"actions": []}
    db_path = args.db_path

    if args.refresh_directory:
        directory_result = StockDirectoryEngine.refresh_all(db_path=db_path)
        result["stock_directory_refresh"] = directory_result
        result["actions"].append("refresh_directory")
        if directory_result.get("status") == "error":
            print("名錄同步失敗；原有名錄快取已保留。", directory_result.get("error"))
        elif directory_result.get("status") == "degraded":
            print("名錄已更新，但官方證券種類來源不完整；ETF 身分保留未知。")
        else:
            print(f"名錄同步完成：{directory_result.get('rows')} 筆；官方分類 {directory_result.get('official_etf_classifications')} 筆。")

    if args.sync_shareholding:
        try:
            holder_df = ChipEngine._fetch_shareholding_distribution_full(use_cache=False, db_path=db_path)
            if holder_df is None or holder_df.empty:
                err = getattr(ChipEngine, "_last_fetch_error", {}).get("shareholding", "資料來源沒有回傳有效快照")
                result["shareholding_sync"] = {"status": "error", "message": str(err)}
                print("TDCC 集保持股同步失敗：", err)
            else:
                sync = DatabaseEngine.load_data_source_sync(db_path=db_path)
                sync_row = sync[sync["source_key"] == "tdcc_shareholding"] if not sync.empty else sync
                meta = sync_row.iloc[0].to_dict() if not sync_row.empty else {}
                result["shareholding_sync"] = {
                    "status": "ok", "raw_rows": int(len(holder_df)),
                    "source_data_date": meta.get("source_data_date"), "record_count": meta.get("record_count"),
                }
                print(f"TDCC 下載/保存成功：原始資料 {len(holder_df)} 列，報告日期 {meta.get('source_data_date')}，快照代碼數 {meta.get('record_count')}。")
        except Exception as exc:
            result["shareholding_sync"] = {"status": "error", "message": f"{type(exc).__name__}: {exc}"}
            print("TDCC 集保持股同步失敗：", result["shareholding_sync"]["message"])
        result["actions"].append("sync_shareholding")

    if args.backfill_event_etf:
        try:
            backfill = backfill_event_etf_classification(db_path=db_path)
            result["event_etf_backfill"] = backfill
            print("事件 ETF 身分回填：", {k: backfill.get(k) for k in ("status", "rows", "filled_from_official_directory", "still_unknown")})
        except Exception as exc:
            result["event_etf_backfill"] = {"status": "error", "message": f"{type(exc).__name__}: {exc}"}
            print("事件 ETF 回填失敗：", result["event_etf_backfill"]["message"])
        result["actions"].append("backfill_event_etf")

    if args.repair_invalid_ohlcv:
        try:
            repair = DataMaintenanceEngine.repair_invalid_ohlcv(
                db_path=db_path, refresh_from_source=not args.no_source_refresh
            )
            result["ohlcv_repair"] = repair
            print("OHLCV 修復結果：", {
                "before_invalid_rows": repair.get("before_invalid_rows"),
                "archived_original_rows": (repair.get("prearchive") or {}).get("archived_original_rows"),
                "refreshed_tickers": repair.get("refreshed_tickers"),
                "source_replaced_archives": (repair.get("source_replacement") or {}).get("source_replaced_archives"),
                "after_invalid_rows": repair.get("after_invalid_rows"),
                "awaiting_source": repair.get("archived_rows_still_awaiting_source"),
                "quarantined_rows": (repair.get("quarantine") or {}).get("quarantined_rows"),
            })
        except Exception as exc:
            result["ohlcv_repair"] = {"status": "error", "message": f"{type(exc).__name__}: {exc}"}
            print("OHLCV 修復失敗：", result["ohlcv_repair"]["message"])
        result["actions"].append("repair_invalid_ohlcv")

    report = DataQualityEngine.inspect(db_path=db_path, max_price_age_days=args.max_price_age_days)
    result["final_data_quality_status"] = report.get("status")
    result["final_data_quality_issues"] = report.get("issues", [])
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    output_dir = args.output_dir or os.path.join(project_root, "research", "output")
    report_json, report_md = _write_report(report, output_dir)
    result["report_json"] = report_json
    result["report_markdown"] = report_md
    result_path = os.path.join(output_dir, "data_maintenance_last_run.json")
    temp_path = result_path + ".tmp"
    with open(temp_path, "w", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2, default=str)
    os.replace(temp_path, result_path)

    print(f"最終資料品質狀態：{report.get('status')}")
    print(f"資料品質 JSON：{report_json}")
    print(f"資料品質報告：{report_md}")
    for message in DataQualityEngine.format_messages(report):
        print(f"- {message}")

    action_errors = any(
        isinstance(result.get(key), dict) and result[key].get("status") == "error"
        for key in ("stock_directory_refresh", "shareholding_sync", "event_etf_backfill", "ohlcv_repair")
    )
    return 1 if action_errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
