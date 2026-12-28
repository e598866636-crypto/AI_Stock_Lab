"""法人連續買賣超測試（v2.9.56）。"""
import pandas as pd

from engines.streak_stats import compute_streaks, streak_summary, _connect


def _df():
    rows = []
    for i, (f, t) in enumerate([(1000, 500), (2000, 500), (-500, 500), (3000, -100)]):
        rows.append({"date": f"2026-12-{20+i}", "code": "2330", "name": "台積電",
                     "foreign_net": f * 1000, "trust_net": t * 1000, "dealer_net": 0})
    for i in range(4):
        rows.append({"date": f"2026-12-{20+i}", "code": "2409", "name": "友達",
                     "foreign_net": -1000_000, "trust_net": 0, "dealer_net": 0})
    return pd.DataFrame(rows)


def test_compute_streaks():
    out = compute_streaks(_df(), "foreign").set_index("code")
    assert out.loc["2330", "streak"] == 1  # 前一日賣超中斷
    assert out.loc["2330", "direction"] == "買超"
    # v2.9.70：賣超天數改正數＋direction，signed_streak 保留有號值
    assert out.loc["2409", "streak"] == 4
    assert out.loc["2409", "direction"] == "賣超"
    assert out.loc["2409", "signed_streak"] == -4
    assert out.loc["2409", "cum_lots"] == -4000
    trust = compute_streaks(_df(), "trust").set_index("code")
    assert trust.loc["2330", "streak"] == 1
    assert trust.loc["2330", "direction"] == "賣超"


def test_streak_summary_from_db(tmp_path):
    db = str(tmp_path / "t.db")
    conn = _connect(db)
    conn.executemany("INSERT INTO inst_daily_history VALUES (?,?,?,?,?,?)",
                     [(r.date, r.code, r.name, r.foreign_net, r.trust_net, r.dealer_net)
                      for r in _df().itertuples()])
    conn.commit(); conn.close()
    s = streak_summary("foreign", db_path=db)
    assert s["latest_date"] == "2026-12-23" and s["stored_days"] == 4
    assert s["counts"]["sell>=3"] == 1
    assert s["sell_top"][0]["code"] == "2409"
    assert s["sell_top"][0]["streak"] == 4  # 賣超天數正數
    assert s["sell_top"][0]["direction"] == "賣超"


def test_filter_streak_rows_by_days():
    from engines.streak_stats import filter_streak_rows
    # 新格式（正天數＋direction）與舊格式（負天數）篩選結果一致
    rows = [{"code": "a", "streak": 3, "direction": "買超"},
            {"code": "b", "streak": 5, "direction": "買超"},
            {"code": "c", "streak": 10, "direction": "賣超"},
            {"code": "d", "streak": -5}]
    assert len(filter_streak_rows(rows, "全部", 5)) == 4
    assert [r["code"] for r in filter_streak_rows(rows, "至少", 5)] == ["b", "c", "d"]
    assert [r["code"] for r in filter_streak_rows(rows, "剛好", 5)] == ["b", "d"]
    assert filter_streak_rows(rows, "至少", 20) == []


def test_universe_excludes_warrants_etf_and_variants(tmp_path):
    """v2.9.59：追蹤檔數只計普通股，權證/ETF/代號變體不灌水。"""
    from engines.streak_stats import ordinary_codes
    assert "6285" in ordinary_codes() and "2330" in ordinary_codes()
    assert not any(len(c) != 4 or not c.isdigit() for c in ordinary_codes())
    db = str(tmp_path / "t.db")
    conn = _connect(db)
    rows = []
    for code, name in [("6285", "啟��"), ("6285.TW", "啟��"), ("0050", "元大台灣50"),
                       ("030001", "某權證"), ("2330", "台積電")]:
        for i in range(3):
            rows.append((f"2026-12-{21+i}", code, name, -1000_000, 0, 0))
    conn.executemany("INSERT OR REPLACE INTO inst_daily_history VALUES (?,?,?,?,?,?)", rows)
    conn.commit(); conn.close()
    s = streak_summary("foreign", db_path=db)
    assert s["universe"] == 2  # 6285 + 2330，變體去重、ETF/權證排除
    names = {r["code"]: r["name"] for r in s["sell_all"]}
    assert names["6285"] == "啟碁"  # 亂碼修正
    assert s["counts"]["sell>=3"] == 2
    assert len(s["sell_all"]) == 2  # 全體名單供篩選計數


def test_seed_directory_no_garbled_names():
    import csv, os
    seed = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "data", "seed_stock_directory.csv")
    with open(seed, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert not [r for r in rows if "�" in r["name"]]
    assert {r["code"]: r["name"] for r in rows}["6285"] == "啟碁"


def test_backfill_days_single_source_defaults():
    import inspect
    from engines.streak_stats import (BACKFILL_DAYS, MAX_BACKFILL_DAYS,
                                      streak_summary, sync_streak_history)
    assert BACKFILL_DAYS == 40 and MAX_BACKFILL_DAYS == BACKFILL_DAYS
    assert inspect.signature(sync_streak_history).parameters["days"].default == BACKFILL_DAYS
    assert inspect.signature(streak_summary).parameters["window_days"].default == BACKFILL_DAYS


def test_sync_fills_recent_even_when_db_already_full(tmp_path, monkeypatch):
    """存滿舊天數後仍補最新交易日（舊版以總天數判斷會永遠不更新）。"""
    import engines.streak_stats as ss
    from datetime import date as real_date

    class FakeDate(real_date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 24)  # 週四
    monkeypatch.setattr(ss, "date", FakeDate)
    db = str(tmp_path / "t.db")
    conn = ss._connect(db)
    conn.executemany("INSERT INTO inst_daily_history VALUES (?,?,?,?,?,?)",
                     [(f"2026-10-{d:02d}", "2330", "台積電", 1, 0, 0)
                      for d in range(1, 29)])
    conn.commit(); conn.close()

    def fake_day(day, session=None):
        return pd.DataFrame([{"date": day.isoformat(), "code": "2330",
                              "foreign_net": 1000, "trust_net": 0, "dealer_net": 0}])
    monkeypatch.setattr(ss, "fetch_institutional_day", fake_day)
    monkeypatch.setattr(ss, "fetch_tpex_institutional_day",
                        lambda day, session=None: pd.DataFrame())
    out = ss.sync_streak_history(days=5, db_path=db, throttle_seconds=0)
    assert out["fetched"] == ["2026-12-24", "2026-12-23", "2026-12-22",
                              "2026-12-21", "2026-12-18"]
    assert out["backfill_days"] == ss.BACKFILL_DAYS


def test_summary_window_capped_at_backfill_days(tmp_path):
    from datetime import date, timedelta
    db = str(tmp_path / "t.db")
    conn = _connect(db)
    rows, d, added = [], date(2026, 12, 24), 0
    while added < 45:
        if d.weekday() < 5:
            rows.append((d.isoformat(), "2330", "台積電", 1000_000, 0, 0))
            added += 1
        d -= timedelta(days=1)
    conn.executemany("INSERT INTO inst_daily_history VALUES (?,?,?,?,?,?)", rows)
    conn.commit(); conn.close()
    s = streak_summary("foreign", db_path=db)
    assert s["window_days"] == 40 and s["stored_days"] == 40
    assert s["total_stored_days"] == 45
    assert s["buy_top"][0]["streak"] == 40


def test_parse_tpex_institutional_positional_groups():
    import pytest
    from datetime import date
    from engines.streak_stats import parse_tpex_institutional_payload
    fields = ["代號", "名稱"] + ["買進股數", "賣出股數", "買賣超股數"] * 7 \
        + ["三大法人買賣超股數合計"]
    # 外資主體 +100、外資自營 +20、外資合計 +120；投信 -30；
    # 自營自行 +10、避險 -50、自營合計 -40；三大合計 +50
    row = ["8069", "元太",
           "200", "100", "100", "30", "10", "20", "230", "110", "120",
           "10", "40", "-30", "50", "40", "10", "10", "60", "-50",
           "60", "100", "-40", "50"]
    payload = {"stat": "ok", "date": "20261224",
               "tables": [{"fields": fields, "data": [row]}]}
    df = parse_tpex_institutional_payload(payload, date(2026, 12, 24))
    r = df.iloc[0]
    assert (r["foreign_net"], r["trust_net"], r["dealer_net"]) == (120, -30, -40)
    bad = {"stat": "ok", "date": "20261223",
           "tables": [{"fields": fields, "data": [row]}]}
    with pytest.raises(ValueError):
        parse_tpex_institutional_payload(bad, date(2026, 12, 24))


def test_legacy_otc_zero_dates_detected(tmp_path):
    """舊版上櫃假零歷史須被偵測，sync 才能重抓覆寫。"""
    import sqlite3
    from engines.streak_stats import _connect, _legacy_zero_dates, otc_codes
    db = str(tmp_path / "t.db")
    conn = _connect(db)
    otc = sorted(otc_codes())[:150]
    assert len(otc) == 150
    conn.executemany(
        "INSERT INTO inst_daily_history VALUES (?,?,?,?,?,?)",
        [("2026-12-24", c, "", 0, 0, 0) for c in otc]
        + [("2026-12-23", c, "", 1000, 0, 0) for c in otc])
    conn.commit()
    assert _legacy_zero_dates(conn) == {"2026-12-24"}
    conn.close()
