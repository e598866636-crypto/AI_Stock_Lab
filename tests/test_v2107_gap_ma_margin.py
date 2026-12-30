"""v2.11.0：未回補缺口・均線排列糾結榜＋官方融資融券榜＋MI_MARGN 新格式。"""
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def _prices(ticker, closes, highs=None, lows=None, end="2026-12-29"):
    dates = pd.bdate_range(end=end, periods=len(closes))
    return pd.DataFrame({
        "ticker": ticker, "date": [d.strftime("%Y-%m-%d") for d in dates],
        "open": closes,
        "high": highs or [c * 1.005 for c in closes],
        "low": lows or [c * 0.995 for c in closes],
        "close": closes, "volume": [1000] * len(closes)})


def test_unfilled_gap_up_and_filled_excluded():
    from engines.gap_ma_board import build_gap_ma_boards
    # 甲：平盤 100 後跳空至 110 區間且未回補（low 始終 > 前高 100.5）
    closes = [100.0] * 120 + [110, 111, 112]
    highs = [100.5] * 120 + [111, 112, 113]
    lows = [99.5] * 120 + [109, 110, 111]
    # 乙：跳空後跌回缺口下緣以下 = 已回補，不入榜
    closes2 = [100.0] * 120 + [110, 105, 100]
    highs2 = [100.5] * 120 + [111, 106, 101]
    lows2 = [99.5] * 120 + [109, 104, 99]
    # 丙：平盤對照（代表日眾數）
    df = pd.concat([_prices("1111", closes, highs, lows),
                    _prices("2222", closes2, highs2, lows2),
                    _prices("3333", [50.0] * 123)], ignore_index=True)
    r = build_gap_ma_boards(df, names={"1111": "甲"})
    assert r["as_of"] == "2026-12-29" and r["eligible"] == 3
    up = r["boards"]["unfilled_gap_up"]
    assert list(up["代號"]) == ["1111"]
    row = up.iloc[0]
    assert row["缺口下緣"] == 100.5 and row["缺口上緣"] == 109
    assert row["形成距今交易日"] == 2 and row["缺口寬度%"] > 8


def test_unfilled_gap_down():
    from engines.gap_ma_board import build_gap_ma_boards
    closes = [100.0] * 120 + [90, 89, 88]
    highs = [100.5] * 120 + [91, 90, 89]
    lows = [99.5] * 120 + [89, 88, 87]
    df = pd.concat([_prices("1111", closes, highs, lows),
                    _prices("3333", [50.0] * 123)], ignore_index=True)
    r = build_gap_ma_boards(df)
    down = r["boards"]["unfilled_gap_down"]
    assert list(down["代號"]) == ["1111"]
    assert down.iloc[0]["缺口上緣"] == 99.5
    assert down.iloc[0]["收盤距缺口近緣%"] < 0


def test_ma_alignment_and_convergence():
    from engines.gap_ma_board import build_gap_ma_boards
    # 穩定上升：多頭排列；穩定下降：空頭排列；平盤：糾結
    up = [50.0 + i * 0.5 for i in range(150)]
    down = [125.0 - i * 0.5 for i in range(150)]
    flat = [80.0] * 150
    df = pd.concat([_prices("1111", up), _prices("2222", down),
                    _prices("3333", flat)], ignore_index=True)
    r = build_gap_ma_boards(df)
    assert list(r["boards"]["ma_bull_alignment"]["代號"]) == ["1111"]
    assert list(r["boards"]["ma_bear_alignment"]["代號"]) == ["2222"]
    conv = r["boards"]["ma_convergence"]
    assert "3333" in list(conv["代號"])
    assert conv.iloc[0]["均線差距%"] <= 3.0


def test_gap_ma_nonrep_and_empty():
    from engines.gap_ma_board import build_gap_ma_boards
    a = _prices("1111", [100.0] * 125)
    b = _prices("2222", [100.0] * 125, end="2026-12-24")
    c = _prices("3333", [100.0] * 125)
    r = build_gap_ma_boards(pd.concat([a, b, c], ignore_index=True))
    assert r["excluded_nonrep"] == 1 and r["eligible"] == 2
    assert build_gap_ma_boards(None)["eligible"] == 0
    assert build_gap_ma_boards(pd.DataFrame())["as_of"] is None


_MARGIN_FIELDS = ["代號", "名稱", "買進", "賣出", "現金償還", "前日餘額",
                  "今日餘額", "次一營業日限額", "買進", "賣出", "現券償還",
                  "前日餘額", "今日餘額", "次一營業日限額", "資券互抵", "註記"]


def _margin_payload(rows, date="20261229"):
    return {"stat": "OK", "date": date, "tables": [
        {"title": "信用交易統計", "fields": ["項目"], "data": [["融資"]]},
        {"title": "融資融券彙總 (股票)", "fields": _MARGIN_FIELDS,
         "data": rows}]}


def test_margin_parse_identity_and_boards():
    from engines.market_boards import margin_boards, parse_margin_rows
    rows = [
        ["　", "合計", "1", "1", "0", "10", "10", "0",
         "0", "0", "0", "0", "0", "0", "0", " "],
        # 甲：融資 +500、融券 +300、券資比 800/2500=32%
        ["1111", "甲", "600", "100", "0", "2,000", "2,500", "9,999",
         "0", "300", "0", "500", "800", "9,999", "0", " "],
        # 乙：融資 -400
        ["2222", "乙", "0", "400", "0", "3,000", "2,600", "9,999",
         "10", "0", "0", "100", "90", "9,999", "0", " "],
        # 丙：恆等式不成立（2000+600-100 != 9999）剔除
        ["3333", "丙", "600", "100", "0", "2,000", "9,999", "9,999",
         "0", "0", "0", "0", "0", "9,999", "0", " "],
        # 丁：融資餘額小、券資比高但 <1000 張不入券資比榜
        ["4444", "丁", "0", "0", "0", "100", "100", "9,999",
         "0", "0", "0", "90", "90", "9,999", "0", " "],
    ]
    parsed = parse_margin_rows(_margin_payload(rows))
    assert [r["code"] for r in parsed] == ["1111", "2222", "4444"]
    b = margin_boards(parsed, invalid_rows=1)
    assert b["status"] == "ok" and b["date"] == "2026-12-29"
    assert b["invalid_rows"] == 1
    assert [r["code"] for r in b["margin_increase"]] == ["1111"]
    assert b["margin_increase"][0]["margin_change_pct"] == 25.0
    assert [r["code"] for r in b["margin_decrease"]] == ["2222"]
    assert [r["code"] for r in b["short_increase"]] == ["1111"]
    assert [r["code"] for r in b["short_ratio"]] == ["1111"]
    assert b["short_ratio"][0]["short_margin_ratio_pct"] == 32.0


def test_margin_fetch_fallback_and_unavailable():
    from engines.market_boards import fetch_margin_board
    good = _margin_payload([
        ["1111", "甲", "600", "100", "0", "2,000", "2,500", "9,999",
         "0", "300", "0", "500", "800", "9,999", "0", " "]])
    calls = []

    def getter(url, timeout=20):
        calls.append(url)
        if "date=20261229" in url:
            return good
        return {"stat": "很抱歉，沒有符合條件的資料"}

    r = fetch_margin_board(getter=getter)
    # 未指定日期：今日起回退，命中 20261229 時明示資料日
    assert r["status"] == "ok" and r["date"] == "2026-12-29"
    r2 = fetch_margin_board("20261230", getter=getter)
    assert r2["status"] == "unavailable" and r2["margin_increase"] == []
    assert "attempted_dates" in r2


def test_chip_engine_margin_tables_format(monkeypatch):
    from engines.chip_engine import ChipEngine
    payload = _margin_payload([
        ["2330", "台積電", "390", "224", "13", "27,085", "27,238",
         "6,483,091", "12", "0", "0", "28", "16", "6,483,091", "1", " "],
        ["9999", "壞列", "1", "0", "0", "100", "999", "0",
         "0", "0", "0", "0", "0", "0", "0", " "],
    ])

    class _Resp:
        def json(self):
            return payload

    monkeypatch.setattr(ChipEngine, "_get_with_retry",
                        staticmethod(lambda *a, **k: _Resp()))
    df = ChipEngine._fetch_margin_single_day("20261229")
    assert list(df["代號"]) == ["2330"]  # 恆等式不成立列剔除
    row = df.iloc[0]
    assert row["融資今日餘額"] == 27238 and row["融資增減"] == 153
    assert row["融券今日餘額"] == 16 and row["融券增減"] == -12


def test_version_and_ui_wiring():
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'APP_VERSION = "v2.12.1"' in app
    assert "min_logic_version=121" in app
    assert (ROOT / "VERSION.txt").read_text(encoding="utf-8").strip() == \
        "TQAI Pro Enterprise v2.12.1"
    assert "v2.12.1" in (ROOT / "README.md").read_text(encoding="utf-8")
    assert "v2.12.1" in (ROOT / "替換說明.md").read_text(encoding="utf-8")
    ui = (ROOT / "engines/ui_ranking_workspace.py").read_text(encoding="utf-8")
    assert "LOGIC_VERSION = 121" in ui
    assert "gap_ma_board" in ui and "未回補缺口" in ui
    assert "fetch_margin_board" in ui and "券資比" in ui
    for mod, logic in (("gap_ma_board", 121), ("market_boards", 121),
                       ("chip_engine", 107)):
        src = (ROOT / f"engines/{mod}.py").read_text(encoding="utf-8")
        assert f"LOGIC_VERSION = {logic}" in src, mod
