"""engines/valuation_history.py — PER/PBR 分位估值與河流圖價格帶（v2.9.95）。

概念借鏡公開估值工具的「本益比河流圖／歷史分位」使用方式，原創實作。
官方估值端點（TWSE BWIBBU_ALL／TPEx peratio）只有最新一期全市場快照、
無歷史參數，因此本模組把每日快照累積進本機 SQLite
（valuation_snapshots），累積滿 MIN_HISTORY 筆才給分位；不足時明示
累積中筆數與涵蓋期間，不以短樣本冒充歷史分位、不回補編造過去。

口徑：
- pe＝官方本益比（股價 ÷ 近四季 EPS TTM）；pb＝官方股價淨值比；
  dividend_yield＝官方殖利率（%）；close＝當日收盤（本機 stock_prices）。
- 分位＝累積歷史中 <= 目前值的比例（%）；分位帶為歷史值的
  10/25/50/75/90 百分位（線性內插）。
- 河流圖價格帶：以目前 EPS TTM（推算值＝close ÷ pe，pe>0 才成立）
  乘上各 PE 分位帶，得到「若 EPS 不變、PE 回到該分位」的推算價格；
  EPS 會隨財報變動，此為口徑標明的推算，不是目標價或買賣訊號。
- 雲端檔案系統不持久，重啟後累積可能清空，UI 須明示。
"""
import math
import os
import sqlite3

LOGIC_VERSION = 95
MIN_HISTORY = 20
BAND_PERCENTILES = (10, 25, 50, 75, 90)
SOURCE_LABEL = "TWSE/TPEx 官方 OpenAPI 估值快照（BWIBBU_ALL／peratio）每日累積"

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS valuation_snapshots ("
    "date TEXT NOT NULL, code TEXT NOT NULL, pe REAL, pb REAL,"
    " dividend_yield REAL, close REAL, source TEXT,"
    " PRIMARY KEY (date, code))"
)


def _connect(db_path=None):
    if db_path is None:
        from engines.config import resolve_db_path
        db_path = resolve_db_path(None)
    parent = os.path.dirname(os.path.abspath(db_path))
    os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute(_SCHEMA)
    return conn


def _num(value):
    try:
        if value in (None, "", "-", "--"):
            return None
        out = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(out) or math.isinf(out) else out


def _row_fields(code, row):
    row = row or {}
    return (
        str(code).strip().upper().replace(".TW", "").replace(".TWO", ""),
        _num(row.get("pe", row.get("pe_ratio"))),
        _num(row.get("pb", row.get("price_to_book"))),
        _num(row.get("dividend_yield", row.get("dividend_yield_pct"))),
        _num(row.get("close")),
    )


def record_valuation_snapshot(rows, date, db_path=None, source=SOURCE_LABEL) -> dict:
    """記錄一日全市場估值快照（同日同檔冪等，不覆寫既有列）。

    rows：{code: {...}} 或 iterable of dict（含 code 欄）；欄位接受
    pe/pe_ratio、pb/price_to_book、dividend_yield(_pct)、close。
    PE/PB/殖利率/收盤全缺的列略過不寫（不寫空殼冒充累積）。
    回傳 {date, written, skipped_existing, skipped_empty, total_rows}。
    """
    date = str(date)[:10]
    if isinstance(rows, dict):
        items = [(code, row) for code, row in rows.items()]
    else:
        items = [(r.get("code"), r) for r in (rows or [])]
    written = skipped_existing = skipped_empty = 0
    conn = _connect(db_path)
    try:
        for code, row in items:
            code, pe, pb, dy, close = _row_fields(code, row)
            if not code or (pe is None and pb is None and dy is None
                            and close is None):
                skipped_empty += 1
                continue
            cur = conn.execute(
                "INSERT OR IGNORE INTO valuation_snapshots"
                "(date,code,pe,pb,dividend_yield,close,source)"
                " VALUES(?,?,?,?,?,?,?)",
                (date, code, pe, pb, dy, close, source))
            if cur.rowcount:
                written += 1
            else:
                skipped_existing += 1
        conn.commit()
        total = conn.execute(
            "SELECT COUNT(*) FROM valuation_snapshots WHERE date=?",
            (date,)).fetchone()[0]
    finally:
        conn.close()
    return {"date": date, "written": written,
            "skipped_existing": skipped_existing,
            "skipped_empty": skipped_empty, "total_rows": int(total)}


def _quantile(sorted_vals, pct):
    """線性內插百分位值（pct 0-100）；空回 None。"""
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * pct / 100.0
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return sorted_vals[lo] * (1 - frac) + sorted_vals[hi] * frac


def _percentile_of(sorted_vals, current):
    """目前值在歷史中的分位（<= 目前值比例 %）；缺值回 None。"""
    if current is None or not sorted_vals:
        return None
    below_or_equal = sum(1 for v in sorted_vals if v <= current)
    return round(below_or_equal / len(sorted_vals) * 100, 1)


def valuation_percentile(code, db_path=None, current=None) -> dict:
    """單檔估值分位：目前 PE/PB、歷史分位、分位帶與河流圖價格帶。

    current 可傳 {pe, pb, close} 覆寫顯示用目前值（例如官方今日快照
    尚未落庫）；未傳則用累積歷史最新一列。歷史筆數 < MIN_HISTORY 時
    status='accumulating'，分位與分位帶為 None 並明示筆數/涵蓋期間。
    """
    code = str(code).strip().upper().replace(".TW", "").replace(".TWO", "")
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            "SELECT date,pe,pb,dividend_yield,close FROM valuation_snapshots"
            " WHERE code=? ORDER BY date", (code,)).fetchall()
    finally:
        conn.close()
    history = [{"date": r[0], "pe": r[1], "pb": r[2],
                "dividend_yield": r[3], "close": r[4]} for r in rows]
    latest = history[-1] if history else {}
    cur = dict(current or {})
    cur_pe = _num(cur.get("pe", cur.get("pe_ratio", latest.get("pe"))))
    cur_pb = _num(cur.get("pb", cur.get("price_to_book", latest.get("pb"))))
    cur_close = _num(cur.get("close", latest.get("close")))
    n = len(history)
    result = {
        "code": code,
        "status": "ok" if n >= MIN_HISTORY else "accumulating",
        "history_n": n,
        "min_history": MIN_HISTORY,
        "coverage_start": history[0]["date"] if history else None,
        "coverage_end": history[-1]["date"] if history else None,
        "current": {"pe": cur_pe, "pb": cur_pb, "close": cur_close,
                    "date": latest.get("date")},
        "pe_percentile": None, "pb_percentile": None,
        "pe_bands": None, "pb_bands": None,
        "eps_ttm_implied": None, "river_prices": None,
        "source": SOURCE_LABEL,
        "message": None,
    }
    if n < MIN_HISTORY:
        result["message"] = (
            f"估值歷史累積中：目前 {n} 筆"
            + (f"（{result['coverage_start']}～{result['coverage_end']}）"
               if n else "")
            + f"，需 ≥{MIN_HISTORY} 筆才計算分位；官方端點無歷史參數，"
              "不回補編造過去估值。")
        return result
    pe_vals = sorted(r["pe"] for r in history if r["pe"] is not None)
    pb_vals = sorted(r["pb"] for r in history if r["pb"] is not None)
    result["pe_percentile"] = _percentile_of(pe_vals, cur_pe)
    result["pb_percentile"] = _percentile_of(pb_vals, cur_pb)
    result["pe_bands"] = {p: _quantile(pe_vals, p) for p in BAND_PERCENTILES}
    result["pb_bands"] = {p: _quantile(pb_vals, p) for p in BAND_PERCENTILES}
    result["pe_history_n"] = len(pe_vals)
    result["pb_history_n"] = len(pb_vals)
    if cur_pe is not None and cur_pe > 0 and cur_close is not None:
        eps_ttm = cur_close / cur_pe
        result["eps_ttm_implied"] = eps_ttm
        result["river_prices"] = {
            p: (band * eps_ttm if band is not None else None)
            for p, band in result["pe_bands"].items()}
        result["river_note"] = (
            "河流圖價格帶推算口徑：目前 EPS TTM（推算＝收盤÷PE）"
            f"約 {eps_ttm:.2f} 元 × 各 PE 歷史分位帶；假設 EPS 不變，"
            "非目標價、非買賣訊號。")
    else:
        result["river_note"] = (
            "河流圖價格帶缺項：目前 PE 非正值或收盤缺失，"
            "無法推算 EPS TTM，不編造。")
    return result
