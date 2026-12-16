from research.bagger_registry import list_candidates, save_candidates


def test_batch_registry_refuses_invalid_result_without_partial_write(tmp_path):
    path = tmp_path / "watchlist.json"
    valid = {"valid": True, "ticker": "A", "company_name": "A", "scenarios": {}, "facts": {}, "assumptions": {}, "score_breakdown": {}, "warnings": []}
    invalid = {"valid": False, "ticker": "B", "errors": ["bad"]}
    try:
        save_candidates([valid, invalid], str(path))
    except ValueError:
        pass
    else:
        raise AssertionError("invalid batch must be rejected")
    assert list_candidates(str(path)) == []


def test_batch_registry_writes_all_valid_results_together(tmp_path):
    path = tmp_path / "watchlist.json"
    valid_a = {"valid": True, "ticker": "A", "company_name": "A", "scenarios": {}, "facts": {}, "assumptions": {}, "score_breakdown": {}, "warnings": []}
    valid_b = {"valid": True, "ticker": "B", "company_name": "B", "scenarios": {}, "facts": {}, "assumptions": {}, "score_breakdown": {}, "warnings": []}
    saved = save_candidates([valid_a, valid_b], str(path))
    assert len(saved) == 2
    assert [r["ticker"] for r in list_candidates(str(path))] == ["A", "B"]
