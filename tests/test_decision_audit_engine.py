import json
from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from engines.decision_audit_engine import DecisionAuditEngine


def _consensus(decision="🟡 WATCH（測試）"):
    return {
        "decision": decision,
        "decision_reasons": ["測試理由"],
        "failed_gates": [{"code": "test_gate", "severity": "block", "message": "測試閘門"}],
        "votes": {"技術面": ("偏多", 1), "籌碼面": ("資料不足", 0)},
        "bullish_count": 1, "bearish_count": 0, "neutral_count": 0,
        "total_dims": 1, "potential_dims": 2, "data_coverage_pct": 50.0,
        "agreement_pct": 100, "market_data_date": "2026-10-14",
        "market_data_age_days": 0, "market_data_freshness": "fresh",
        "market_data_trade_gate": True, "market_data_max_age_days": 7,
        "risk_veto": False, "liquidity_veto": False, "any_veto": False,
        "critical_data_missing": False, "unavailable_dims": ["籌碼面"],
    }


def test_missing_journal_is_valid_empty_state(tmp_path):
    path = tmp_path / "journal.jsonl"
    result = DecisionAuditEngine.verify_journal(str(path))
    assert result["valid"] is True
    assert result["records_checked"] == 0


def test_append_snapshot_is_reproducible_and_sanitizes_nonfinite_values(tmp_path):
    path = tmp_path / "nested" / "journal.jsonl"
    latest = pd.Series({
        "date": pd.Timestamp("2026-10-14"), "close": np.float64(123.45),
        "rsi_14": np.nan, "market_regime": "大盤多頭", "secret_unrelated_payload": "exclude me",
    })
    result = DecisionAuditEngine.append_snapshot(
        "2330", latest, _consensus(), path=str(path),
        recorded_at=datetime.fromisoformat("2026-10-14T12:30:00+08:00"),
    )
    assert result["sequence"] == 1
    assert len(result["record_hash"]) == 64
    verification = DecisionAuditEngine.verify_journal(str(path))
    assert verification["valid"] is True
    assert verification["records_checked"] == 1
    record = json.loads(path.read_text(encoding="utf-8").strip())
    assert record["input_snapshot"]["close"] == 123.45
    assert record["input_snapshot"]["rsi_14"] is None
    assert "secret_unrelated_payload" not in record["input_snapshot"]
    assert record["probability_claimed"] is False


def test_multiple_records_have_sequential_hash_chain(tmp_path):
    path = tmp_path / "journal.jsonl"
    first = DecisionAuditEngine.append_snapshot("2330", {"close": 100}, _consensus(), path=str(path))
    second = DecisionAuditEngine.append_snapshot("2317", {"close": 200}, _consensus("🔴 AVOID"), path=str(path))
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert first["sequence"] == 1
    assert second["sequence"] == 2
    assert records[1]["prev_hash"] == records[0]["record_hash"]
    assert DecisionAuditEngine.verify_journal(str(path))["valid"] is True


def test_tampered_decision_is_detected(tmp_path):
    path = tmp_path / "journal.jsonl"
    DecisionAuditEngine.append_snapshot("2330", {"close": 100}, _consensus(), path=str(path))
    record = json.loads(path.read_text(encoding="utf-8").strip())
    record["decision"] = "改寫後的結論"
    path.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")
    result = DecisionAuditEngine.verify_journal(str(path))
    assert result["valid"] is False
    assert "雜湊驗證失敗" in result["error"]


def test_append_refuses_to_extend_corrupted_chain(tmp_path):
    path = tmp_path / "journal.jsonl"
    DecisionAuditEngine.append_snapshot("2330", {"close": 100}, _consensus(), path=str(path))
    path.write_text(path.read_text(encoding="utf-8").replace("測試理由", "遭竄改理由"), encoding="utf-8")
    with pytest.raises(ValueError, match="決策紀錄鏈驗證失敗"):
        DecisionAuditEngine.append_snapshot("2330", {"close": 101}, _consensus(), path=str(path))


def test_malformed_json_is_reported(tmp_path):
    path = tmp_path / "journal.jsonl"
    path.write_text('{not-json}\n', encoding="utf-8")
    result = DecisionAuditEngine.verify_journal(str(path))
    assert result["valid"] is False
    assert "JSON 格式錯誤" in result["error"]


def test_recent_records_are_newest_first_and_limit_is_bounded(tmp_path):
    path = tmp_path / "journal.jsonl"
    for ticker in ("2330", "2317", "2454"):
        DecisionAuditEngine.append_snapshot(ticker, {"close": 100}, _consensus(), path=str(path))
    result = DecisionAuditEngine.read_recent(str(path), limit=2)
    assert result["verification"]["valid"] is True
    assert [x["ticker"] for x in result["records"]] == ["2454", "2317"]


def test_concurrent_same_process_appends_keep_sequence_and_chain_valid(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    path = tmp_path / "journal.jsonl"
    def save(index):
        return DecisionAuditEngine.append_snapshot(
            f"T{index:04d}", {"close": 100 + index}, _consensus(), path=str(path)
        )
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(save, range(12)))
    assert sorted(item["sequence"] for item in results) == list(range(1, 13))
    assert DecisionAuditEngine.verify_journal(str(path))["records_checked"] == 12
