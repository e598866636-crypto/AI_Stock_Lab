"""v2.9.81：雙軌收斂第二步、集保累積、調整價對帳、OOS 儀表。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_version():
    assert 'APP_VERSION = "v2.10.0"' in (ROOT / "app.py").read_text(encoding="utf-8")
    assert "v2.10.0" in (ROOT / "VERSION.txt").read_text(encoding="utf-8")


def test_unified_actor_row_both_engines():
    from engines.streak_core import actor_streak_row
    from engines.chip_flow_engine import ChipFlowEngine
    vals = [1000, -2000, 3000, 4000, 5000]
    row = actor_streak_row(vals)
    assert row["streak"] == 3 and row["direction"] == "買超"
    assert row["cum_lots"] == 12.0 and row["cum5_lots"] == 11.0
    cf = ChipFlowEngine._streak_from_series(vals)
    for k in row:
        if k != "direction":
            assert cf[k] == row[k]
    assert cf["direction"] == "buy" and cf["direction_zh"] == "買超"
    src = (ROOT / "engines/streak_stats.py").read_text(encoding="utf-8")
    assert "actor_streak_row" in src


def test_shareholding_accumulation():
    from engines.data_foundation import shareholding_accumulation
    one = shareholding_accumulation(["2026-12-11"])
    assert one["snapshots"] == 1 and not one["can_compare"]
    assert one["next_expected"] == "2026-12-18"
    many = shareholding_accumulation(["2026-12-11", "2026-12-18"], count=2)
    assert many["can_compare"] and "2 期" in many["message"]
    assert shareholding_accumulation([])["snapshots"] == 0


def test_reconcile_official_close():
    from engines.data_foundation import reconcile_official_close
    out = reconcile_official_close(
        {"2330": 2120.0, "0050": 60.0, "9999": 10.0},
        {"2330": 2120.0, "0050": 65.0, "8888": 10.0})
    assert out["compared"] == 2 and out["matched"] == 1
    assert out["diffs"][0]["code"] == "0050"
    assert "調整價" in out["diffs"][0]["note"]
    assert out["cached_only"] == 1 and out["official_only"] == 1


def test_oos_accumulation():
    from engines.data_foundation import oos_accumulation
    out = oos_accumulation(oos_trading_days=6)
    assert out["quarters_complete"] == 0 and out["days_to_next_quarter"] == 57
    assert "凍結" in out["status"]
    assert oos_accumulation(oos_trading_days=63)["quarters_complete"] == 1
