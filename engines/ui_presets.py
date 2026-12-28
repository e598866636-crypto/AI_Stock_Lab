"""engines/ui_presets.py — 參考站功能使用方式吸收（v2.9.64，原創實作）。

借鏡概念（不抄版面/原文、不抓專有資料）：
- Darvish 多子圖技術分析 / WantGoo 技術線圖：子圖一鍵預設組合，免逐項勾選。
- CMoney 籌碼K線自選股小分格：最近查詢快速切換。
- WantGoo 排行：欄位排序 + 門檻篩選 + 顯示檔數。
純函數、無 Streamlit 依賴，可單元測試。
"""

LOGIC_VERSION = 86  # v2.9.73 籌碼中心頁籤新名；app 以此偵測熱重載舊模組

KZONE_PRESETS = {
    "趨勢量價": ["成交量", "MACD", "KD"],
    "籌碼": ["成交量", "外資", "投信", "自營商"],
    "動能": ["成交量", "RSI", "KD", "分數"],
    "全覽": ["成交量", "外資", "MACD", "KD", "RSI", "分數"],
}
DEFAULT_PRESET = "趨勢量價"


def preset_panels(name):
    """回傳預設組合的子圖清單（複本）；未知名稱回預設組合。"""
    return list(KZONE_PRESETS.get(name, KZONE_PRESETS[DEFAULT_PRESET]))


def push_recent(recent, code, name="", limit=8):
    """最近查詢清單：新查詢置前、同代號去重、截斷上限。回新清單。"""
    code = str(code or "").strip()
    if not code:
        return list(recent or [])
    out = [{"code": code, "name": str(name or "")}]
    for item in recent or []:
        if str(item.get("code", "")).strip() != code:
            out.append({"code": str(item["code"]), "name": str(item.get("name", ""))})
    return out[: max(int(limit), 1)]


def dedupe_recent(recent, limit=8):
    """最近查詢去重（保留首次出現順序）：舊 session 可能含重複代號。"""
    seen, out = set(), []
    for item in recent or []:
        code = str((item or {}).get("code", "")).strip()
        if code and code not in seen:
            seen.add(code)
            out.append({"code": code, "name": str(item.get("name", ""))})
    return out[: max(int(limit), 1)]


def sort_filter_ranking(df, sort_by="trend_score", ascending=False,
                        min_score=None, top_n=20, score_col="trend_score"):
    """排行排序/篩選：門檻過濾後排序取前 N；欄位缺失時安全降級。"""
    if df is None or len(df) == 0:
        return df
    out = df
    if min_score is not None and score_col in out.columns:
        out = out[out[score_col] >= min_score]
    if sort_by in out.columns:
        out = out.sort_values(sort_by, ascending=bool(ascending))
    return out.head(max(int(top_n), 1))


def health_light(trend_score, mom60_pct=None, above_sma60=None):
    """持股狀態檢視燈號（概念借鏡 CMoney 持股狀態檢視，原創規則）。

    只用 TQAI 已有狀態量：trend_score、60日漲幅、季線位置。
    回 (燈號, 說明)；資料不足回灰燈，不編造。狀態描述非買賣建議。
    """
    try:
        score = float(trend_score)
    except (TypeError, ValueError):
        return ("⚪ 灰燈", "資料不足，無法狀態檢視")
    if score != score:  # NaN
        return ("⚪ 灰燈", "資料不足，無法狀態檢視")
    weak_mom = mom60_pct is not None and float(mom60_pct) < 0
    if score >= 70 and above_sma60 is not False and not weak_mom:
        return ("🟢 綠燈", "趨勢強勢且動能正向")
    if score < 45 or above_sma60 is False:
        return ("🔴 紅燈", "趨勢偏弱或跌破季線")
    return ("🟡 黃燈", "趨勢中性，待確認")


# 焦點條件清單（概念借鏡 CMoney 焦點股官方策略；只列 TQAI 有資料來源者）
FOCUS_STRATEGIES = [
    {"name": "外資投信外資投信同向買超", "where": "📊 籌碼中心・法人連續買賣超頁籤",
     "desc": "外資與投信同向連續買超≥3日（外資投信同向買超）"},
    {"name": "強勢趨勢交集", "where": "🏆 市場排行",
     "desc": "強勢 ∩ 60日正報酬，排除 ETF"},
    {"name": "法人連買排行", "where": "📊 籌碼中心・法人連續買賣超頁籤",
     "desc": "依法人別與天數篩選連買/連賣"},
    {"name": "Anna 波段候選", "where": "🎯 Anna 策略候選",
     "desc": "趨勢強度指數≥70 且流動性/乖離過濾通過"},
]


def save_strategy(store, name, params, limit=10):
    """選股策略儲存（概念借鏡 WantGoo 策略儲存一鍵刷新）：session 內保存。

    store 為 dict（名稱→參數 dict）；同名覆寫；超過上限移除最舊。回新 dict。
    """
    name = str(name or "").strip()
    out = dict(store or {})
    if not name:
        return out
    out.pop(name, None)
    out[name] = dict(params or {})
    while len(out) > max(int(limit), 1):
        out.pop(next(iter(out)))
    return out
