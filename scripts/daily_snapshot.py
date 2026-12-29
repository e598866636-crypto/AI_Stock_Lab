"""每日籌碼/集保快照 + 訊號凍結/對帳（排程入口，v2.9.87）。
用法：python scripts/daily_snapshot.py [--db-path PATH]
Windows 工作排程器每日盤後（如 17:00）執行即可；失敗步驟會明示於輸出與 log。
"""
import argparse, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from engines.snapshot_schedule import run_daily_snapshots

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-path", default=None)
    args = ap.parse_args()
    _result = run_daily_snapshots(db_path=args.db_path)
    print(json.dumps(_result, ensure_ascii=False, indent=2))
    _failed = [k for k, v in _result.items()
               if isinstance(v, dict) and v.get("status") == "error"]
    sys.exit(1 if _failed else 0)  # v2.9.97 排程器可偵測失敗
