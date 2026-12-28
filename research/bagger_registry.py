# -*- coding: utf-8 -*-
"""Small local registry for 100-bagger research snapshots.

Writes are atomic within one process. This is not a multi-process database;
back up the JSON file before replacing the project package.
"""
from __future__ import annotations
import json
import os
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

_DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "bagger_watchlist.json"
_LOCK = threading.RLock()


def _path(path: Optional[str] = None) -> Path:
    p = Path(path) if path else _DEFAULT_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def list_candidates(path: Optional[str] = None) -> List[Dict[str, Any]]:
    p = _path(path)
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"長期複利研究候選檔無法讀取，為避免覆寫損壞資料已停止：{exc}") from exc
    if not isinstance(data, list):
        raise ValueError("長期複利研究候選檔格式錯誤，預期為 JSON 陣列。")
    return data


def save_candidates(results: List[Dict[str, Any]], path: Optional[str] = None) -> List[Dict[str, Any]]:
    """Atomically append a batch after validating every result first."""
    if not results:
        raise ValueError("沒有可保存的研究結果。")
    invalid = [i for i, result in enumerate(results) if not result or not result.get("valid")]
    if invalid:
        raise ValueError("批次包含無效研究結果，已拒絕整批保存；錯誤列索引：" + ", ".join(map(str, invalid)))
    p = _path(path)
    with _LOCK:
        records = list_candidates(str(p))
        added = []
        for result in results:
            record = {
                "case_id": uuid.uuid4().hex,
                "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "ticker": result.get("ticker"),
                "company_name": result.get("company_name"),
                "classification": result.get("classification"),
                "score": result.get("score"),
                "coverage_pct": result.get("coverage_pct"),
                "source_date": result.get("source_date"),
                "available_date": result.get("available_date"),
                "as_of_date": result.get("as_of_date"),
                "source_age_days": result.get("source_age_days"),
                "source_verified": result.get("source_verified"),
                "scenarios": result.get("scenarios"),
                "facts": result.get("facts"),
                "assumptions": result.get("assumptions"),
                "score_breakdown": result.get("score_breakdown"),
                "warnings": result.get("warnings"),
                "disclosure": result.get("disclosure"),
                "engine_version": result.get("engine_version"),
            }
            added.append(record)
        records.extend(added)
        fd, tmp_name = tempfile.mkstemp(prefix=p.name + ".", suffix=".tmp", dir=str(p.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                json.dump(records, f, ensure_ascii=False, indent=2, allow_nan=False)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_name, p)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        return added


def save_candidate(result: Dict[str, Any], path: Optional[str] = None) -> Dict[str, Any]:
    """Append one research snapshot with the same atomic guarantees as batch save."""
    return save_candidates([result], path)[0]


def delete_candidate(case_id: str, path: Optional[str] = None) -> bool:
    p = _path(path)
    with _LOCK:
        records = list_candidates(str(p))
        kept = [r for r in records if r.get("case_id") != case_id]
        if len(kept) == len(records):
            return False
        fd, tmp_name = tempfile.mkstemp(prefix=p.name + ".", suffix=".tmp", dir=str(p.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                json.dump(kept, f, ensure_ascii=False, indent=2, allow_nan=False)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_name, p)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        return True
