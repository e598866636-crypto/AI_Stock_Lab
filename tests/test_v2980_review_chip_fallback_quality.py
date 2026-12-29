"""v2.9.80：重新檢視、籌碼拆分、快取備援、品質分級。"""
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "app.py").read_text(encoding="utf-8")


def test_version_and_chip_workspace_extracted():
    assert 'APP_VERSION = "v2.10.5"' in APP
    assert "v2.10.5" in (ROOT / "VERSION.txt").read_text(encoding="utf-8")
    assert (ROOT / "CHANGELOG_v2.9.80.md").exists()
    mod = (ROOT / "engines/ui_chip_workspace.py").read_text(encoding="utf-8")
    assert "LOGIC_VERSION = 94" in mod
    assert "def render_chip_workspace" in mod
    assert "render_chip_workspace" in APP


def test_notice_fallback_uses_last_good_cache(tmp_path):
    from engines import notice_disposal as nd

    cache = str(tmp_path / "cache.json")
    rows = [{"code": "1591", "name": "駿吉", "market": "上櫃",
             "kind": "attention", "date": date(2026, 12, 24),
             "detail": "x", "period_start": None, "period_end": None,
             "measure": ""}]
    nd._save_cache(cache, "TPEx注意", rows, date(2026, 12, 24))
    loaded, saved_on = nd._load_cache(cache, "TPEx注意")
    assert saved_on == "2026-12-24"
    assert loaded[0]["code"] == "1591"
    assert loaded[0]["date"] == date(2026, 12, 24)

    class FailSession:
        def get(self, *a, **k):
            raise TimeoutError("boom")

    data = nd.fetch_notice_disposal(today=date(2026, 12, 28),
                                    session=FailSession(),
                                    sleep=lambda s: None,
                                    cache_path=cache)
    assert "TPEx注意" in data["fallback_sources"]
    assert data["attention_count"] == 1
    assert any("上次成功快取備援" in m for m in data["missing"])


def test_quality_info_messages_separate():
    from engines.data_quality_engine import DataQualityEngine
    report = {"issues": [
        {"code": "a", "severity": "info", "message": "已知限制"},
        {"code": "b", "severity": "warning", "message": "需確認"},
    ]}
    assert DataQualityEngine.format_messages(report) == ["需確認"]
    assert DataQualityEngine.format_info_messages(report) == ["已知限制"]
