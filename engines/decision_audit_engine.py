# -*- coding: utf-8 -*-
"""Tamper-evident local decision journal for TQAI Pro.

This is an append-only JSONL audit trail with a SHA-256 hash chain. It records
what the rule-based engine saw and concluded at save time. It is not a legal
immutable log: a user with filesystem access can still rewrite the whole file.
No network calls are made and no orders are placed.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import uuid
import threading
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

import numpy as np
import pandas as pd

try:
    from zoneinfo import ZoneInfo
    _TAIPEI_TZ = ZoneInfo("Asia/Taipei")
except Exception:  # pragma: no cover - fallback for unusual Python builds
    _TAIPEI_TZ = None


class DecisionAuditEngine:
    SCHEMA_VERSION = 1
    RULESET_VERSION = "2.9.14"
    # Prevent two Streamlit sessions in the same Python process from allocating
    # the same sequence number at the same time. This is an in-process lock;
    # multiple independent app processes should use separate journal files.
    _APPEND_LOCK = threading.RLock()
    ZERO_HASH = "0" * 64
    DEFAULT_PATH = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "data", "decision_journal.jsonl"
    )

    # Select bounded, human-interpretable inputs; deliberately do not dump the
    # entire row, which may include unrelated objects or unbounded payloads.
    SNAPSHOT_FIELDS = (
        "date", "open", "high", "low", "close", "volume", "is_intraday_estimate",
        "ema_8", "sma_20", "sma_60", "sma_200", "atr_14", "rsi_14",
        "macd_hist", "rvol", "volatility_ratio", "obv", "obv_sma",
        "ai_score", "bull_score", "bear_score", "market_regime", "stage_label",
        "momentum_grade", "ticker", "industry",
    )

    @classmethod
    def _safe(cls, value: Any) -> Any:
        """Convert pandas/numpy/date values to strict JSON-compatible values."""
        if value is None or value is pd.NA or value is pd.NaT:
            return None
        if isinstance(value, np.generic):
            value = value.item()
        if isinstance(value, (datetime, date)):
            return value.isoformat()
        if isinstance(value, Path):
            return str(value)
        if isinstance(value, bool):
            return value
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            return value if np.isfinite(value) else None
        if isinstance(value, dict):
            return {str(k): cls._safe(v) for k, v in value.items()}
        if isinstance(value, (list, tuple, set)):
            return [cls._safe(v) for v in value]
        if isinstance(value, (pd.Timestamp,)):
            return value.isoformat()
        if isinstance(value, str):
            return value[:2000]
        try:
            missing = pd.isna(value)
            if isinstance(missing, (bool, np.bool_)) and missing:
                return None
        except (TypeError, ValueError):
            pass
        # Last resort: represent unsupported objects for traceability without
        # allowing a non-JSON object to break the UI action.
        return str(value)[:2000]

    @staticmethod
    def _canonical(record: Dict[str, Any]) -> str:
        return json.dumps(record, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), allow_nan=False)

    @classmethod
    def _digest(cls, record_without_hash: Dict[str, Any]) -> str:
        return hashlib.sha256(cls._canonical(record_without_hash).encode("utf-8")).hexdigest()

    @classmethod
    def _read_records(cls, path: str):
        records = []
        if not os.path.exists(path):
            return records, None
        try:
            with open(path, "r", encoding="utf-8") as f:
                for line_number, raw in enumerate(f, 1):
                    if not raw.strip():
                        continue
                    try:
                        record = json.loads(raw)
                    except json.JSONDecodeError as exc:
                        return records, f"第 {line_number} 行 JSON 格式錯誤：{exc.msg}"
                    if not isinstance(record, dict):
                        return records, f"第 {line_number} 行不是 JSON 物件"
                    records.append(record)
        except OSError as exc:
            return records, f"無法讀取紀錄檔：{exc}"
        return records, None

    @classmethod
    def verify_journal(cls, path: Optional[str] = None) -> Dict[str, Any]:
        """Verify line format, sequential numbering, previous-hash links and hashes."""
        path = path or cls.DEFAULT_PATH
        records, read_error = cls._read_records(path)
        if read_error:
            return {"valid": False, "records_checked": len(records), "last_hash": None,
                    "error": read_error, "path": path}
        previous = cls.ZERO_HASH
        for expected_seq, record in enumerate(records, 1):
            line_number = expected_seq
            if record.get("sequence") != expected_seq:
                return {"valid": False, "records_checked": expected_seq - 1,
                        "last_hash": previous, "error": f"第 {line_number} 筆序號不連續", "path": path}
            if record.get("prev_hash") != previous:
                return {"valid": False, "records_checked": expected_seq - 1,
                        "last_hash": previous, "error": f"第 {line_number} 筆前序雜湊不一致", "path": path}
            actual_hash = record.get("record_hash")
            body = {k: v for k, v in record.items() if k != "record_hash"}
            expected_hash = cls._digest(body)
            if not isinstance(actual_hash, str) or not hmac.compare_digest(actual_hash, expected_hash):
                return {"valid": False, "records_checked": expected_seq - 1,
                        "last_hash": previous, "error": f"第 {line_number} 筆紀錄雜湊驗證失敗", "path": path}
            previous = actual_hash
        return {"valid": True, "records_checked": len(records), "last_hash": previous,
                "error": None, "path": path}

    @classmethod
    def append_snapshot(
        cls,
        ticker: str,
        latest: Any,
        consensus: Dict[str, Any],
        *,
        path: Optional[str] = None,
        recorded_at: Optional[datetime] = None,
        extra_context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Serialize local appends to prevent duplicate sequence numbers between sessions."""
        with cls._APPEND_LOCK:
            return cls._append_snapshot_impl(
                ticker, latest, consensus, path=path,
                recorded_at=recorded_at, extra_context=extra_context,
            )

    @classmethod
    def _append_snapshot_impl(
        cls,
        ticker: str,
        latest: Any,
        consensus: Dict[str, Any],
        *,
        path: Optional[str] = None,
        recorded_at: Optional[datetime] = None,
        extra_context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Append a reproducible decision snapshot; refuse to extend a broken chain."""
        path = path or cls.DEFAULT_PATH
        parent = os.path.dirname(os.path.abspath(path))
        os.makedirs(parent, exist_ok=True)

        verification = cls.verify_journal(path)
        if not verification["valid"]:
            raise ValueError("決策紀錄鏈驗證失敗，為避免掩蓋問題，拒絕追加：" + str(verification["error"]))

        if recorded_at is None:
            recorded_at = datetime.now(_TAIPEI_TZ) if _TAIPEI_TZ else datetime.now().astimezone()
        elif recorded_at.tzinfo is None:
            recorded_at = recorded_at.replace(tzinfo=_TAIPEI_TZ or timezone.utc)

        if hasattr(latest, "to_dict"):
            latest_map = latest.to_dict()
        elif isinstance(latest, dict):
            latest_map = latest
        else:
            latest_map = {}
        input_snapshot = {field: cls._safe(latest_map[field])
                          for field in cls.SNAPSHOT_FIELDS if field in latest_map}

        votes = {}
        for dim, value in (consensus.get("votes") or {}).items():
            if isinstance(value, (tuple, list)):
                label = value[0] if len(value) else None
                score = value[1] if len(value) > 1 else None
            elif isinstance(value, dict):
                label, score = value.get("label"), value.get("score")
            else:
                label, score = value, None
            votes[str(dim)] = {"label": cls._safe(label), "score": cls._safe(score)}

        event = {
            "schema_version": cls.SCHEMA_VERSION,
            "ruleset_version": cls.RULESET_VERSION,
            "sequence": verification["records_checked"] + 1,
            "event_id": uuid.uuid4().hex,
            "recorded_at": recorded_at.isoformat(timespec="seconds"),
            "prev_hash": verification["last_hash"] or cls.ZERO_HASH,
            "ticker": str(ticker).strip()[:32],
            "decision": cls._safe(consensus.get("decision")),
            "decision_reasons": cls._safe(consensus.get("decision_reasons", [])),
            "failed_gates": cls._safe(consensus.get("failed_gates", [])),
            "votes": votes,
            "counts": {
                key: cls._safe(consensus.get(key)) for key in (
                    "bullish_count", "bearish_count", "neutral_count", "total_dims",
                    "potential_dims", "data_coverage_pct", "agreement_pct"
                )
            },
            "market_data": {
                key: cls._safe(consensus.get(key)) for key in (
                    "market_data_date", "market_data_age_days", "market_data_freshness",
                    "market_data_trade_gate", "market_data_max_age_days"
                )
            },
            "risk": {
                key: cls._safe(consensus.get(key)) for key in (
                    "risk_veto", "liquidity_veto", "any_veto", "critical_data_missing",
                    "unavailable_dims"
                )
            },
            "input_snapshot": input_snapshot,
            "extra_context": cls._safe(extra_context or {}),
            "probability_claimed": False,
            "disclosure": "規則式決策快照；分數/共識不代表經校準的未來報酬機率。",
        }
        event["record_hash"] = cls._digest(event)
        try:
            with open(path, "a", encoding="utf-8", newline="\n") as f:
                f.write(cls._canonical(event) + "\n")
                f.flush()
                os.fsync(f.fileno())
        except OSError as exc:
            raise OSError(f"無法寫入決策紀錄：{exc}") from exc
        # Verify what was just persisted rather than assuming writes are perfect.
        final_verification = cls.verify_journal(path)
        if not final_verification["valid"]:
            raise IOError("決策快照已寫入，但鏈驗證未通過：" + str(final_verification["error"]))
        return {"sequence": event["sequence"], "event_id": event["event_id"],
                "record_hash": event["record_hash"], "path": path,
                "records_checked": final_verification["records_checked"]}

    @classmethod
    def read_recent(cls, path: Optional[str] = None, limit: int = 20) -> Dict[str, Any]:
        path = path or cls.DEFAULT_PATH
        try:
            limit = max(1, min(int(limit), 500))
        except (TypeError, ValueError):
            limit = 20
        records, read_error = cls._read_records(path)
        verification = cls.verify_journal(path)
        if read_error:
            return {"records": [], "verification": verification, "error": read_error}
        return {"records": list(reversed(records[-limit:])),
                "verification": verification, "error": None}


if __name__ == "__main__":  # pragma: no cover - exercised manually as a CLI
    import sys
    result = DecisionAuditEngine.verify_journal()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(0 if result.get("valid") else 2)
