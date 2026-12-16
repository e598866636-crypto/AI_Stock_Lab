from engines.seed_bootstrap import ensure_seed_directory


def test_seed_loads_into_empty_db(tmp_path):
    db = str(tmp_path / "t.db")
    r = ensure_seed_directory(db_path=db)
    assert r["status"] == "ok" and r["rows"] > 2000
    r2 = ensure_seed_directory(db_path=db)
    assert r2["status"] == "skipped"
