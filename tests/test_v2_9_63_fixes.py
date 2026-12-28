"""v2.9.63 雲端驗證殘留修復測試。"""
from datetime import date

import requests

from engines.chip_report import fetch_chip_report
from engines.operation_desk import _liquidity
from engines.risk_engine import RiskEngine
from engines.signal_conditions import CONDITIONS
from engines.streak_stats import streak_summary, _connect


class _FailSession:
    """模擬雲端 TPEx 失敗：summary/index 回 525，其餘拋連線錯誤。"""
    def get(self, url, params=None, headers=None, timeout=None):
        if "tpex.org.tw" in url:
            resp = requests.Response()
            resp.status_code = 525
            raise requests.exceptions.HTTPError("525", response=resp)
        raise requests.exceptions.ConnectionError("down")


def test_chip_report_missing_reason_not_none():
    rep = fetch_chip_report(date(2026, 12, 24), session=_FailSession())
    assert "三大法人現貨(上櫃)" in rep["missing"]
    assert "525" in rep["missing_reasons"]["三大法人現貨(上櫃)"]
    assert rep["inst_cash_otc"] == {}
    assert all(v is None for v in rep["inst_cash_combined"].values())


def test_streak_denominator_identity(tmp_path):
    db = str(tmp_path / "t.db")
    conn = _connect(db)
    rows = []
    # 2330 連買、2409 連賣、2317 最新日零方向、9999 視窗內消失（不在最新日）
    for i in range(3):
        d = f"2026-12-{21+i}"
        rows += [(d, "2330", "台積電", 1000, 0, 0),
                 (d, "2409", "友達", -1000, 0, 0),
                 (d, "2317", "鴻海", 1000 if i < 2 else 0, 0, 0)]
    rows.append(("2026-12-21", "2454", "聯發科", 5000, 0, 0))  # 之後消失
    conn.executemany("INSERT INTO inst_daily_history VALUES (?,?,?,?,?,?)", rows)
    conn.commit(); conn.close()
    s = streak_summary("total", db_path=db)
    c = s["counts"]
    assert s["universe"] == 3
    assert c["buy_total"] + c["sell_total"] + c["zero_total"] == s["universe"]
    assert "2454" not in {r["code"] for r in s["buy_all"] + s["sell_all"]}


def test_atr_position_anchor_consistency():
    out = RiskEngine.compute_atr_position_size(1_000_000, 100.0, 7.2,
                                               risk_pct_per_trade=1.0)
    assert out["status"] == "ok"
    assert out["position_value"] == round(out["shares"] * out["anchor_price"], 0)


def test_zero_liquidity_is_missing_not_zero_yi():
    lots, value = _liquidity({"近20日均量": 0, "近20日均成交金額": 0})
    assert lots is None and value is None


def test_conditions_deduped():
    assert len(CONDITIONS) == 13
    assert "趨勢狀態分數≥70" not in CONDITIONS
    assert "trend_score≥70" in CONDITIONS
