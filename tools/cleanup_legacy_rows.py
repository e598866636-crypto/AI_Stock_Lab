"""舊資料列清理工具（v2.9.77）：預設 dry-run 只盤點。

用法：
  python tools/cleanup_legacy_rows.py [--db data/tqai.db]
  python tools/cleanup_legacy_rows.py --apply [--include-zero-volume]

--apply 會先備份 DB（.bak-時間戳）再刪除未來日期/無效 OHLC 列；
零成交量列預設保留（可能停牌），須 --include-zero-volume 才刪。
"""
import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from engines.legacy_cleanup import apply_cleanup, scan_legacy_rows  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="舊資料列清理（預設 dry-run）")
    ap.add_argument("--db", default=__import__("engines.config",fromlist=["DEFAULT_DB_PATH"]).DEFAULT_DB_PATH)
    ap.add_argument("--apply", action="store_true", help="實際刪除（先備份）")
    ap.add_argument("--include-zero-volume", action="store_true")
    args = ap.parse_args()

    report = scan_legacy_rows(args.db)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not args.apply:
        print("dry-run：未刪除任何資料。加 --apply 才實際清理（會先備份）。")
        return 0
    backup = f"{args.db}.bak-{datetime.now():%Y%m%d-%H%M%S}"
    shutil.copy2(args.db, backup)
    print(f"已備份：{backup}")
    print(json.dumps(apply_cleanup(args.db, include_zero_volume=args.include_zero_volume),
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
