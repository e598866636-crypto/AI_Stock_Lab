from engines.stock_directory_engine import StockDirectoryEngine
from research.event_inventory import backfill_event_etf_classification

HTML = """<table><tr><td>有價證券代號及名稱</td><td>產業別</td></tr>
<tr><td>股票</td><td></td></tr>
<tr><td>2330 台積電</td><td>半導體業</td></tr>
<tr><td>ETF</td><td></td></tr>
<tr><td>0050 元大台灣50</td><td></td></tr>
<tr><td>認購(售)權證</td><td></td></tr>
<tr><td>030001 某權證</td><td></td></tr></table>"""


def test_directory_section_filter():
    df = StockDirectoryEngine._extract_market_records(HTML, "listed")
    assert set(df["code"]) == {"2330", "0050"}
    row = df.set_index("code")
    assert row.loc["0050", "is_etf"] == True
    assert row.loc["2330", "is_etf"] == False
    assert (df["etf_classification_status"] == "official").all()


def test_event_backfill_missing_csv_skips(tmp_path):
    r = backfill_event_etf_classification(events_csv_path=str(tmp_path / "none.csv"))
    assert r["status"] == "skipped"
