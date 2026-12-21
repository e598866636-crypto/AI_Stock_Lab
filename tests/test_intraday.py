# -*- coding: utf-8 -*-
from engines.intraday import SECTOR_INDICES, parse_msg


def test_parse_index_msg():
    q = parse_msg({"c": "t00", "n": "發行量加權股價指數", "z": "39595.69",
                   "y": "38437.38", "o": "38879.71", "h": "39621.20",
                   "l": "38759.42", "d": "20261221", "t": "12:28:00"})
    assert q["change_pct"] == 3.01
    assert q["traded"] is True and q["time"] == "12:28:00"


def test_parse_stock_untraded_uses_prev_close():
    q = parse_msg({"c": "2330", "n": "台積電", "z": "-", "y": "2125",
                   "d": "20261221", "t": "09:00:00", "v": "0"})
    assert q["price"] == 2125 and q["change_pct"] == 0.0 and q["traded"] is False


def test_parse_invalid():
    assert parse_msg({}) is None
    assert parse_msg({"c": "x"}) is None
    assert parse_msg(None) is None


def test_sector_indices_unique():
    codes = [c for c, _ in SECTOR_INDICES]
    assert len(codes) == len(set(codes)) and "t24" in codes
