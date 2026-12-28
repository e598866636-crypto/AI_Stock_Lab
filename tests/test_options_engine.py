"""選擇權 PC ratio 單一來源測試（v2.9.60）：options_engine 共用 chip_report。"""
import engines.options_engine as oe
from engines.chip_report import PC_RATIO_CALIBER


def test_options_engine_uses_chip_report_pc_source(monkeypatch):
    rows = [{"date": "2026-12-23", "put_volume": 323386, "call_volume": 427470,
             "pc_volume_ratio": 75.65, "put_oi": 32997, "call_oi": 72583,
             "pc_ratio": 45.46},
            {"date": "2026-12-24", "put_volume": 133483, "call_volume": 106583,
             "pc_volume_ratio": 125.24, "put_oi": 57700, "call_oi": 96253,
             "pc_ratio": 59.95}]
    monkeypatch.setattr(oe, "fetch_pc_ratio_history",
                        lambda start, end, session=None: rows)
    df = oe.OptionsEngine.fetch_txo_put_call_ratio(use_cache=False)
    assert list(df.columns) == ["date", "put_volume", "call_volume",
                                "pcr_volume_pct", "put_oi", "call_oi", "pcr_oi_pct"]
    assert df.iloc[-1]["date"] == "2026/12/24"
    assert df.iloc[-1]["pcr_oi_pct"] == 59.95
    report = oe.OptionsEngine.build_pcr_report(use_cache=False)
    assert report["status"] == "ok" and report["pcr_oi_pct"] == 59.95
    assert report["pc_ratio_caliber"] == PC_RATIO_CALIBER
    assert report["put_oi"] == 57700 and report["call_oi"] == 96253


def test_options_engine_failure_returns_empty(monkeypatch):
    def boom(start, end, session=None):
        raise RuntimeError("network down")
    monkeypatch.setattr(oe, "fetch_pc_ratio_history", boom)
    assert oe.OptionsEngine.fetch_txo_put_call_ratio(use_cache=False).empty
    assert oe.OptionsEngine.build_pcr_report(use_cache=False)["status"] == "unavailable"
