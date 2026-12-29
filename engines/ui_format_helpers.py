"""engines/ui_format_helpers.py — 個股頁純顯示/格式化輔助（v2.9.61 自 app.py 抽離）。

只做格式化與狀態標籤，不抓資料、不算分數，行為與抽離前一致。
"""

# v2.9.71.1：供 app.py 熱重載守衛判斷模組新舊（711 = v2.9.71.1）。
LOGIC_VERSION = 712

import math

# v2.9.70-D：五套實驗評分滿分各不相同，不得宣稱「五套 100 分」。
# 實際滿分查核（公式層級，非設計宣稱）：
# - ai_score：clip 0–100，但 bull 上限 100、bear 下限 40，
#   raw = 0.6*100 + 0.4*(100-40) = 84，風控乘數 ≤1，公式可達上限 84。
# - momentum：九層合計 100；第⑦ RS Rank 15 分＋第⑧相對成交量 10 分
#   未評時實際滿分 75（只缺一層分別為 85／90）。
# - Breakout：設計 100；產業題材 20＋基本面 3新2益 15 未評時實際 65，
#   法人主力籌碼 20 分無資料時再扣（全缺實際 45）。
# - CAN SLIM：設計 100；ETF 排除 C/A（各 15）後實際 70；
#   一般股缺資料項以 0 分計、不排除，須逐項看缺項標示。
# - 基本面綜合評估五維：設計 100，但籌碼面公式上限僅 17/20
#   （法人 5＋融資融券 4＋OBV 5＋量能 3），全評實際滿分 97；
#   基本面／財務面缺資料給中性 10 分、籌碼面退化代理時實際滿分更低，
#   以各區塊標示的「實際滿分／未評維度」為準。
EXPERIMENTAL_SCORE_WARNING = (
    "⚠️ 實驗評分（未驗證）共五套、滿分各不相同："
    "ai_score 公式可達上限 84 分（clip 0–100 非可達滿分）；"
    "動能強度（實驗）（momentum）完整評分 100 分，未評 RS Rank（15 分）與"
    "相對成交量排名（10 分）時實際滿分 75 分（只缺一層為 85／90 分）；"
    "Breakout 七層設計 100 分，產業題材（20 分）與基本面 3新2益（15 分）"
    "未評時實際滿分 65 分，法人主力籌碼（20 分）無資料時再扣；"
    "CAN SLIM 設計 100 分，ETF 排除 C/A 後實際滿分 70 分，"
    "一般股缺資料項以 0 分計（見逐項缺項標示）；"
    "基本面綜合評估（實驗）五維設計 100 分，籌碼面公式上限 17/20，"
    "全評實際滿分 97 分，缺項（中性分／代理）時更低（見實際滿分標示）。"
    "五套彼此重疊、同一技術事實會被多次計分，權重多為先驗設定，"
    "短線預測力經因子 IC 檢驗接近零（見 docs/FACTOR_IC_2026-12-16.md）。"
    "僅供研究對照，不應加總、平均或單獨作為買賣依據；預設判讀請看 trend_score＋證據＋13 條件。"
)


def _is_missing(val) -> bool:
    if val is None:
        return True
    try:
        return math.isnan(float(val))
    except (TypeError, ValueError):
        return True


def format_metric_value(val, suffix="", multiplier=1, decimals=1) -> str:
    """與原 app.py 個股頁 _fmt 行為一致：缺值顯示「資料不足」。"""
    if _is_missing(val):
        return "資料不足"
    return f"{float(val) * multiplier:.{decimals}f}{suffix}"


def format_stars(stars, total=5) -> str:
    """證據星等：★ 實心 + ☆ 空心，超出範圍自動夾限。"""
    try:
        n = int(stars)
    except (TypeError, ValueError):
        n = 0
    n = max(0, min(total, n))
    return "★" * n + "☆" * (total - n)


def trend_state_label(score) -> str:
    """trend_score 狀態標籤（描述用，非買賣訊號）。"""
    if _is_missing(score):
        return "資料不足"
    s = float(score)
    if s >= 70:
        return "強勢（trend_score ≥ 70）"
    if s >= 45:
        return "中性（45 ≤ trend_score < 70）"
    return "弱勢（trend_score < 45）"


# ---------------------------------------------------------------------------
# v2.9.70 資料管理／市場總覽顯示統一（子任務 C）
#
# 根因（顯示層）：
# 1) 後端 dict 的 None 進 pandas DataFrame 後，數值欄會被轉成 NaN，
#    Streamlit 直接顯示 "None"/"nan"；metric 用 str(v) 或 .get(k, "未知")
#    在 key 存在但值為 None/NaN 時同樣漏出字串。
# 2) 來源狀態 "due"（待更新）只看「距上次成功同步 > due_hours」，
#    不看資料日期是否已達應有收盤日：週末／盤前 last_success 超過
#    24 小時、但 source_data_date 已等於應有收盤日時仍誤標待更新。
# 3) 計數定義並存：快取股票（get_db_stats，不含 ^ 指數，如 297）
#    vs 品質中心行情代碼（COUNT DISTINCT ticker，含 ^TWII 等指數／
#    代理代碼，如 300）vs 覆蓋率行情代碼（不含指數且須有可解析
#    日期）。數字本身都對，標籤沒寫定義才看似矛盾。
# 本段只做顯示正規化，不改後端判定與資料。
# ---------------------------------------------------------------------------

MISSING_DISPLAY = "缺項"
UNKNOWN_DISPLAY = "未知"

_MISSING_STRINGS = {"", "nan", "none", "nat", "null", "<na>", "n/a", "—", "-"}


def is_missing_display(val) -> bool:
    """顯示層缺值判定：None/NaN/Inf/NaT/空字串/"nan"/"None" 等皆缺值。

    0、False、"0" 不是缺值（未知不得冒充 0，0 也不得冒充未知）。
    """
    if val is None or val is False or val is True:
        return val is None
    if isinstance(val, str):
        return val.strip().lower() in _MISSING_STRINGS
    # pandas NaT / NA 等不 import pandas 的通用判定
    if type(val).__name__ in {"NaTType", "NAType"}:
        return True
    try:
        f = float(val)
    except (TypeError, ValueError):
        return False
    return math.isnan(f) or math.isinf(f)


def display_value(val, missing=MISSING_DISPLAY) -> str:
    """統一缺值顯示：缺值→「缺項」（或指定文案），永不回傳 nan/None 字串。"""
    if is_missing_display(val):
        return missing
    if val is True:
        return "是"
    if val is False:
        return "否"
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    text = str(val).strip()
    return text if text.lower() not in _MISSING_STRINGS else missing


def display_count(val, missing=MISSING_DISPLAY, suffix="") -> str:
    """計數顯示：缺值→缺項（不顯示 0 冒充未知），有值→千分位整數。"""
    if is_missing_display(val):
        return missing
    try:
        return f"{int(round(float(val))):,}{suffix}"
    except (TypeError, ValueError):
        return missing


def sanitize_display_rows(rows, missing=MISSING_DISPLAY):
    """表格列正規化：每格先轉顯示字串，避免 DataFrame 把 None 轉 NaN 顯示。

    接受 list[dict]；非 dict 列包成 {"值": ...}。數字轉字串是刻意的：
    診斷表以可讀為先，CSV 下載仍可解析。
    """
    out = []
    for row in rows or []:
        if isinstance(row, dict):
            out.append({str(k): display_value(v, missing=missing)
                        for k, v in row.items()})
        else:
            out.append({"值": display_value(row, missing=missing)})
    return out


def format_percent_value(val, decimals=2, missing=MISSING_DISPLAY) -> str:
    """百分比顯示：缺值→缺項（不得顯示 0.00% 冒充）；真值極小→<0.01%。

    val 為百分比數值本身（0.5 代表 0.5%）。真值恰為 0 時明示
    「0.00%（真值為 0）」，與缺值區分；0<|val|<0.01（decimals=2）
    顯示「<0.01%」／「>-0.01%」，不四捨五入成 0.00%。
    """
    if is_missing_display(val):
        return missing
    try:
        v = float(val)
    except (TypeError, ValueError):
        return missing
    if math.isnan(v) or math.isinf(v):
        return missing
    if v == 0:
        return f"{0:.{decimals}f}%（真值為 0）"
    threshold = 10 ** (-decimals)
    if abs(v) < threshold:
        return f"<{threshold:.{decimals}f}%" if v > 0 else f">-{threshold:.{decimals}f}%"
    return f"{v:.{decimals}f}%"


def institutional_participation_display(net_shares, volume_shares,
                                        net_date=None, volume_date=None) -> str:
    """法人參與度＝|三大法人合計買賣超（股）|／當日成交量（股）×100%。

    分子或分母缺失、分母 ≤0、或法人資料日與成交量日期不一致時
    一律回「缺項（原因）」，不得以 0.00% 冒充；真值極小由
    format_percent_value 顯示 <0.01%。
    """
    if is_missing_display(net_shares):
        return "缺項（無三大法人買賣超資料）"
    if is_missing_display(volume_shares):
        return "缺項（無同日成交量，分母缺失）"
    try:
        net, volume = float(net_shares), float(volume_shares)
    except (TypeError, ValueError):
        return "缺項（法人買賣超或成交量非數值）"
    if math.isnan(net) or math.isinf(net):
        return "缺項（無三大法人買賣超資料）"
    if math.isnan(volume) or math.isinf(volume) or volume <= 0:
        return "缺項（同日成交量缺失或為 0，分母不可用）"
    if net_date and volume_date and str(net_date)[:10] != str(volume_date)[:10]:
        return (f"缺項（法人資料日 {str(net_date)[:10]} 與成交量日期 "
                f"{str(volume_date)[:10]} 不一致，不跨日相除）")
    return format_percent_value(abs(net) / volume * 100)


SOURCE_STATUS_LABELS = {
    "fresh": "正常", "ok": "正常", "skipped": "正常（未到期略過）",
    "due": "待更新", "stale": "資料過期", "degraded": "部分異常",
    "partial": "部分異常", "error": "同步失敗", "failed": "同步失敗",
    "unknown": "未知／未同步", "blocked": "受阻", "running": "執行中",
    "pending": "執行中", "interrupted": "已中斷（待重新同步）",
    "skipped_stale_source": "來源較舊已跳過（本機較新）",
}


def source_status_label(status) -> str:
    key = display_value(status, missing="unknown").lower()
    return SOURCE_STATUS_LABELS.get(key, "未知／未同步" if key == "unknown" else key)


def _display_date_str(val):
    """取 YYYY-MM-DD 前綴；缺值/不可解析回 None（不編造日期）。"""
    if is_missing_display(val):
        return None
    text = str(val).strip()[:10]
    try:
        from datetime import date as _date
        return _date.fromisoformat(text).isoformat()
    except ValueError:
        return None


def resolve_source_display_status(source, expected_date=None,
                                  cached_tickers=None, cache_target=850) -> str:
    """來源顯示狀態：已達門檻不得標「待更新」。

    只修正 due→fresh 一種誤標，其餘狀態（error/stale/degraded/
    unknown/blocked/running）原樣保留，不粉飾：
    - source_data_date >= 應有收盤日（expected_date）代表資料已達
      目前應有新鮮度，僅同步間隔到期不算待更新；
    - 個股日 K（auto_stock_prices）另須快取達門檻（預設 850 檔），
      覆蓋不足時即使日期新鮮仍是待更新；
    - 無法證明達標（缺日期/缺應有日）時維持 due，不猜測。
    """
    src = source if isinstance(source, dict) else {}
    status = display_value(src.get("status"), missing="unknown").lower()
    if status != "due":
        return status
    src_date = _display_date_str(src.get("source_data_date"))
    expected = _display_date_str(expected_date)
    if src_date is None or expected is None or src_date < expected:
        return status
    if src.get("source_key") == "auto_stock_prices" and cached_tickers is not None:
        if is_missing_display(cached_tickers):
            return status
        try:
            if float(cached_tickers) < float(cache_target):
                return status
        except (TypeError, ValueError):
            return status
    return "fresh"


def latest_date_display(latest_date, expected_date) -> dict:
    """首頁/資料管理日期口徑：分開「最新日K」與「應有收盤日」。

    latest > expected：盤前/盤中當日估計 K（或未來日期異常），
    不是已收盤資料；== 已收盤達標；< 落後應有收盤日；缺值未知。
    """
    latest = _display_date_str(latest_date)
    expected = _display_date_str(expected_date)
    if latest is None:
        kind, label = "unknown", "未知"
    elif expected is None:
        kind, label = "unknown", "應有收盤日未知"
    elif latest > expected:
        kind, label = "intraday_estimate", "盤中估計（未收盤）"
    elif latest == expected:
        kind, label = "closed", "已收盤"
    else:
        kind, label = "lagging", "落後應有收盤日"
    return {
        "latest": latest or UNKNOWN_DISPLAY,
        "expected": expected or UNKNOWN_DISPLAY,
        "kind": kind,
        "label": label,
        "caption": (f"最新日K {latest or UNKNOWN_DISPLAY}（{label}）｜"
                    f"應有收盤日 {expected or UNKNOWN_DISPLAY}"
                    "（最近已收盤交易日，13:30 後含當日；盤中當日K為估計值、收盤後定版）"),
    }
