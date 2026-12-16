import json
import os
import sys
import pandas as pd

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from engines.db_engine import DatabaseEngine
from research.event_inventory import backfill_event_etf_classification


def test_event_etf_backfill_only_uses_official_directory_and_preserves_unknown(tmp_path):
    db = tmp_path / "events.db"
    directory = pd.DataFrame([
        {"code": "0050", "market": "listed", "name": "元大台灣50", "industry": "ETF",
         "is_etf": True, "yf_suffix": ".TW", "etf_classification_status": "official",
         "etf_source": "fixture:official", "etf_heuristic": True},
        {"code": "2330", "market": "listed", "name": "台積電", "industry": "半導體業",
         "is_etf": False, "yf_suffix": ".TW", "etf_classification_status": "official",
         "etf_source": "fixture:official", "etf_heuristic": False},
        {"code": "9999", "market": "listed", "name": "未知代碼", "industry": "",
         "is_etf": False, "yf_suffix": ".TW", "etf_classification_status": "provisional",
         "etf_source": None, "etf_heuristic": False},
    ])
    DatabaseEngine.replace_stock_directory_all(directory, db_path=str(db))
    events = tmp_path / "events.csv"
    pd.DataFrame([
        {"ticker": "0050", "event_date": "2025-01-01", "volume_confirmed": True, "is_etf": False},
        {"ticker": "2330", "event_date": "2025-01-02", "volume_confirmed": True, "is_etf": True},
        {"ticker": "9999", "event_date": "2025-01-03", "volume_confirmed": False, "is_etf": False},
        {"ticker": "8888", "event_date": "2025-01-04", "volume_confirmed": True, "is_etf": False},
    ]).to_csv(events, index=False, encoding="utf-8-sig")
    summary = tmp_path / "summary.json"

    result = backfill_event_etf_classification(str(events), str(summary), db_path=str(db))
    restored = pd.read_csv(events, dtype={"ticker": str})
    map_rows = restored.set_index("ticker")
    assert result["filled_from_official_directory"] == 2
    assert result["still_unknown"] == 2
    assert str(map_rows.loc["0050", "is_etf"]).lower() == "true"
    assert map_rows.loc["0050", "etf_classification_source"] == "official_current_directory"
    assert str(map_rows.loc["2330", "is_etf"]).lower() == "false"
    assert pd.isna(map_rows.loc["9999", "is_etf"])
    assert pd.isna(map_rows.loc["8888", "is_etf"])
    assert pd.isna(map_rows.loc["9999", "etf_classification_source"])
    summary_json = json.loads(summary.read_text(encoding="utf-8"))
    assert summary_json["etf_unknown_count"] == 2
