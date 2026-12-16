from engines.ui_search_helpers import _resolve_stock_search, _resolve_custom_scan_list


def test_code_input_passthrough():
    assert _resolve_stock_search("2330") == ("2330", None, None)


def test_empty_input():
    code, cand, err = _resolve_stock_search("  ")
    assert code is None and err


def test_custom_list_mixed():
    resolved, warnings = _resolve_custom_scan_list("2330,2317")
    assert resolved == ["2330", "2317"] and warnings == []
