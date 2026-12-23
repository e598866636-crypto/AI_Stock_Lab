"""連買連賣統計測試（v2.9.56）。"""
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
    assert out.loc["2409", "streak"] == -4
    assert out.loc["2409", "cum_lots"] == -4000
    trust = compute_streaks(_df(), "trust").set_index("code")
    assert trust.loc["2330", "streak"] == -1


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


def test_filter_streak_rows_by_days():
    from engines.streak_stats import filter_streak_rows
    rows = [{"code": "a", "streak": 3}, {"code": "b", "streak": 5},
            {"code": "c", "streak": -10}, {"code": "d", "streak": -5}]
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
