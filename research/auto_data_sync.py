# -*- coding: utf-8
"""CLI entry point for TQAI automatic data retrieval.

Examples from the project root:
  python -m research.auto_data_sync --profile daily --max-tickers 300 --batch-size 20 --batch-pause 0.5
  python -m research.auto_data_sync --profile daily --universe watchlist --max-tickers 80
  python -m research.auto_data_sync --dry-run
  python -m research.auto_data_sync --profile full --max-tickers 500 --force
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime

from engines.auto_data_sync_engine import AutoDataSyncEngine


def _atomic_json(path: str, payload) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2, default=str)
    os.replace(tmp, path)


def exit_code_for_result(result, strict: bool = False, dry_run: bool = False) -> int:
    """Return scheduler-friendly exit codes: 0 success, 1 fatal, 2 partial/degraded, 3 busy."""
    status = (result or {}).get("status")
    if status == "busy":
        return 3
    if status == "error":
        return 1
    if not dry_run and (result or {}).get("errors"):
        return 2
    if strict and status != "ok":
        return 2
    return 0


def main(argv=None) -> int:
    inferred_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    parser = argparse.ArgumentParser(description="TQAI Pro 自動資料調取／輪替同步引擎")
    parser.add_argument("--project-root", default=inferred_root, help="專案根目錄")
    parser.add_argument("--db-path", default=None, help="SQLite 路徑；預設為專案 data/tqai.db")
    parser.add_argument("--profile", choices=("daily", "full", "custom"), default="daily")
    parser.add_argument("--universe", choices=("directory", "watchlist", "cached"), default="directory")
    parser.add_argument("--max-tickers", type=int, default=None, help="本次最多更新股票數；daily 預設 300，full 預設 500")
    parser.add_argument("--batch-size", type=int, default=20, help="每次批次最多代碼，允許 1–50")
    parser.add_argument("--batch-pause", type=float, default=0.5, help="個股行情批次之間暫停秒數，允許 0–5，降低來源壓力")
    parser.add_argument("--skip-directory", action="store_true", help="不更新官方股票名錄")
    parser.add_argument("--skip-prices", action="store_true", help="不更新個股 OHLCV")
    parser.add_argument("--skip-benchmark", action="store_true", help="不更新加權指數")
    parser.add_argument("--skip-macro", action="store_true", help="不同步總經代理指標")
    parser.add_argument("--skip-news", action="store_true", help="不同步自選股新聞")
    parser.add_argument("--news-max-tickers", type=int, default=20, help="每次最多刷新新聞的追蹤股票數")
    parser.add_argument("--skip-shareholding", action="store_true", help="不同步 TDCC 集保持股")
    parser.add_argument("--skip-event-etf", action="store_true", help="不回填本地事件的 ETF 身分")
    parser.add_argument("--force", action="store_true", help="忽略名錄／集保持股時間間隔，強制重新抓取")
    parser.add_argument("--dry-run", action="store_true", help="只預覽股票池與設定，不發出網路請求")
    parser.add_argument("--strict", action="store_true", help="資料品質為 degraded 時也回傳非零結束碼")
    args = parser.parse_args(argv)

    if args.max_tickers is None:
        args.max_tickers = 500 if args.profile == "full" else 300
    if args.max_tickers < 1 or args.max_tickers > 5000:
        parser.error("--max-tickers 必須介於 1 到 5000")
    if args.batch_size < 1 or args.batch_size > 50:
        parser.error("--batch-size 必須介於 1 到 50")
    if args.batch_pause < 0 or args.batch_pause > 5:
        parser.error("--batch-pause 必須介於 0 到 5 秒")
    if args.news_max_tickers < 1 or args.news_max_tickers > 1000:
        parser.error("--news-max-tickers 必須介於 1 到 1000")

    root = os.path.abspath(args.project_root)
    db_path = args.db_path or os.path.join(root, "data", "tqai.db")

    def progress(event):
        message = event.get("message", "")
        if message:
            print(f"[{event.get('stage', 'sync')}] {message}", flush=True)

    print("=" * 72)
    print("TQAI Pro 自動資料更新")
    print(f"專案：{root}")
    print(f"資料庫：{db_path}")
    print(f"模式：{args.profile}；股票池：{args.universe}；本次上限：{args.max_tickers}")
    print(f"開始：{datetime.now().astimezone().isoformat(timespec='seconds')}")
    result = AutoDataSyncEngine.run(
        profile=args.profile, trigger_type="scheduled_cli" if not sys.stdin.isatty() else "cli",
        db_path=db_path, project_root=root, universe=args.universe, max_tickers=args.max_tickers,
        batch_size=args.batch_size, refresh_directory=not args.skip_directory,
        update_prices=not args.skip_prices, update_benchmark=not args.skip_benchmark,
        update_macro=not args.skip_macro, update_watchlist_news=not args.skip_news,
        sync_shareholding=not args.skip_shareholding, backfill_events=not args.skip_event_etf,
        news_max_tickers=args.news_max_tickers, force=args.force, dry_run=args.dry_run, progress=progress,
        request_pause_seconds=args.batch_pause,
    )
    output_dir = os.path.join(root, "research", "output")
    result_path = os.path.join(output_dir, "auto_data_sync_last_run.json")
    _atomic_json(result_path, result)
    # Keep a compact line-oriented log for task scheduler troubleshooting.
    log_path = os.path.join(output_dir, "auto_data_sync.log")
    os.makedirs(output_dir, exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(result, ensure_ascii=False, default=str) + "\n")
    print("\n執行摘要：")
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    print(f"\nJSON 報告：{result_path}")
    print(f"執行日誌：{log_path}")
    print("=" * 72)
    return exit_code_for_result(result, strict=args.strict, dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
