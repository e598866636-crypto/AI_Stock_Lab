"""engines/signal_conditions.py — 技術條件清單與單一判定來源（v2.9.30，v2.9.70 統一）

借鏡 Darvish 多子圖技術分析 自訂訊號：勾選條件、AND 邏輯、標記在 K 線上。
條件皆為當日可知資訊（因果安全），不回填未來。僅供狀態篩選，
因子研究顯示多數技術條件短期預測力弱，不構成買賣建議。

v2.9.70 追加 E：個股矛盾訊號統一判定來源。
根因（同日同欄位卻互相矛盾）：
1. stock_academy 把「K>D 狀態」標成「KD 黃金交叉」，而 13 條件／證據
   要求「今日 K>D 且前一交易列 K<=D」才算交叉——K 已在 D 之上多日
   時學院顯示黃金交叉、13 條件顯示未觸發。
2. evidence 的 prev 以 df.iloc[idx-1] 取列：idx=0 時繞回最後一列
   （未來資料）、重複日期列／未排序列時 prev 不是前一交易日；
   signal_conditions 用 shift(1)，兩者 prev 定義不同。
3. 「站上」用 >、「跌破」用 <，但部分引擎以「非站上」直接稱跌破，
   close 恰等於均線時一邊說未站上、一邊說跌破。
4. 重複欄位名時 df[col] 回傳 DataFrame，各引擎取值方式不同甚至崩潰；
   缺欄位時有的引擎預設 50/0 假裝有值（academy k_9=50）。
5. app 多子圖區以截斷後的 recent_df 判定，視窗首列的 prev 被切掉，
   與個股頁頂部以完整 df 判定的 13 條件不一致（呼叫端改傳完整 df）。

統一口徑（本模組為唯一判定來源，evidence／academy 引用之）：
- canonical_frame()：依 date 欄排序（可解析時）、同日重複列保留最後
  一列（最新修訂）、重複欄位保留第一欄。prev 一律是 canonical 後的
  前一列（前一交易列），第一列沒有 prev。
- 站上X ＝ close > sma_X；跌破X ＝ close < sma_X；等於時兩者皆 False
  （貼線，既未站上也未跌破）。年線欄位一律 sma_200（與證據/13 條件
  同欄；breakout 的 SMA240 年線濾網是另一口徑，標籤須註明 240）。
- KD黃金交叉 ＝ 今日 k_9>d_9 且 prev k_9<=d_9；KD死亡交叉鏡像；
  K>D 只是「KD多頭排列」狀態，不得稱為交叉。
- judge_at() 回傳 True/False/None：欄位缺失、值為 NaN、或交叉類
  判定缺 prev 時回 None（未知），不以預設值假裝判定；
  latest_status()/evaluate_conditions() 維持布林介面（未知＝False）。
"""
import pandas as pd

LOGIC_VERSION = 70


def _first_col(df, col):
    """取同名欄位的第一欄（重複欄位時 df[col] 會回 DataFrame）。"""
    if col not in df.columns:
        return None
    pos = list(df.columns).index(col)
    return df.iloc[:, pos]


def canonical_frame(df: pd.DataFrame) -> pd.DataFrame:
    """判定用正規化：去重複欄（留第一欄）、依日期排序、同日留最後一列。

    無 date 欄或日期不可解析時保留原列序（不猜測）。不改原 df。
    """
    if df is None or len(df) == 0:
        return df.copy() if df is not None else pd.DataFrame()
    out = df.loc[:, ~df.columns.duplicated()].copy()
    date_col = _first_col(out, "date")
    if date_col is not None:
        parsed = pd.to_datetime(date_col, errors="coerce")
        if parsed.notna().all():
            out = out.assign(_canonical_date=parsed)
            # 同日重複：保留最後出現的一列（最新修訂），再依日期排序
            out = out[~out["_canonical_date"].duplicated(keep="last")]
            out = out.sort_values("_canonical_date", kind="stable")
            out = out.drop(columns=["_canonical_date"])
    return out.reset_index(drop=True)


def _s(df, col):
    """數值欄位（第一欄、轉 numeric）；缺欄回全 NaN 序列。"""
    series = _first_col(df, col)
    if series is None:
        return pd.Series([float("nan")] * len(df), index=df.index, dtype=float)
    return pd.to_numeric(series, errors="coerce")


def _above(df, col):
    return _s(df, "close") > _s(df, col)


def _below(df, col):
    return _s(df, "close") < _s(df, col)


def _kd_golden(df):
    k, d = _s(df, "k_9"), _s(df, "d_9")
    return (k > d) & (k.shift(1) <= d.shift(1))


def _kd_death(df):
    k, d = _s(df, "k_9"), _s(df, "d_9")
    return (k < d) & (k.shift(1) >= d.shift(1))


# 13 條件（UI 清單，名稱與順序不變）
CONDITIONS = {
    "站上月線": lambda d: _above(d, "sma_20"),
    "站上季線": lambda d: _above(d, "sma_60"),
    "均線多頭排列": lambda d: (_s(d, "sma_20") > _s(d, "sma_60")) & (_s(d, "sma_60") > _s(d, "sma_120")),
    "突破布林上軌": lambda d: _above(d, "bb_upper"),
    "KD黃金交叉": _kd_golden,
    "KD超賣": lambda d: _s(d, "k_9") < 20,
    "MACD翻紅": lambda d: (_s(d, "macd_hist") > 0) & (_s(d, "macd_hist").shift(1) <= 0),
    "MACD柱擴張": lambda d: _s(d, "macd_hist") > _s(d, "macd_hist").shift(1),
    "RSI超賣": lambda d: _s(d, "rsi_14") < 30,
    "RSI轉強": lambda d: (_s(d, "rsi_14") > 50) & (_s(d, "rsi_14").shift(1) <= 50),
    "量能放大": lambda d: _s(d, "rvol") > 1.3,
    "OBV多頭": lambda d: _s(d, "obv") > _s(d, "obv_sma"),
    # v2.9.63 去重：ai_score「趨勢強度指數≥70」與 趨勢強度指數≥70 同屬
    # 趨勢強度指數門檻、重複計列，只留預設判讀的 trend_score（共 13 條件）。
    "趨勢強度指數≥70": lambda d: _s(d, "trend_score") >= 70,
}

# 13 條件之外的對照判定（證據/學院引用；不進 UI 13 條件清單）
EXTRA_JUDGEMENTS = {
    "跌破月線": lambda d: _below(d, "sma_20"),
    "跌破季線": lambda d: _below(d, "sma_60"),
    "站上年線": lambda d: _above(d, "sma_200"),
    "跌破年線": lambda d: _below(d, "sma_200"),
    "KD死亡交叉": _kd_death,
    "KD多頭排列": lambda d: _s(d, "k_9") > _s(d, "d_9"),
    "KD空頭排列": lambda d: _s(d, "k_9") < _s(d, "d_9"),
}

ALL_JUDGEMENTS = {**CONDITIONS, **EXTRA_JUDGEMENTS}

# 每個判定需要的欄位；交叉/翻轉類另需 prev 列同欄位
_REQUIRED_COLS = {
    "站上月線": ("close", "sma_20"), "跌破月線": ("close", "sma_20"),
    "站上季線": ("close", "sma_60"), "跌破季線": ("close", "sma_60"),
    "站上年線": ("close", "sma_200"), "跌破年線": ("close", "sma_200"),
    "均線多頭排列": ("sma_20", "sma_60", "sma_120"),
    "突破布林上軌": ("close", "bb_upper"),
    "KD黃金交叉": ("k_9", "d_9"), "KD死亡交叉": ("k_9", "d_9"),
    "KD多頭排列": ("k_9", "d_9"), "KD空頭排列": ("k_9", "d_9"),
    "KD超賣": ("k_9",), "MACD翻紅": ("macd_hist",),
    "MACD柱擴張": ("macd_hist",), "RSI超賣": ("rsi_14",),
    "RSI轉強": ("rsi_14",), "量能放大": ("rvol",),
    "OBV多頭": ("obv", "obv_sma"), "趨勢強度指數≥70": ("trend_score",),
}
_NEEDS_PREV = {"KD黃金交叉", "KD死亡交叉", "MACD翻紅", "MACD柱擴張", "RSI轉強"}


def _known_mask(df, name):
    """該列判定是否有足夠資料（欄位存在、值非 NaN、需 prev 者有 prev）。"""
    mask = pd.Series(True, index=df.index)
    for col in _REQUIRED_COLS.get(name, ()):
        if col not in df.columns:
            return pd.Series(False, index=df.index)
        values = _s(df, col)
        mask &= values.notna()
        if name in _NEEDS_PREV:
            mask &= values.shift(1).notna()
    return mask


def judge_series(df: pd.DataFrame, name: str) -> pd.Series:
    """單一判定的布林序列（canonical 列序；未知列為 False）。"""
    cdf = canonical_frame(df)
    if name not in ALL_JUDGEMENTS or len(cdf) == 0:
        return pd.Series([False] * len(cdf), index=cdf.index, dtype=bool)
    return ALL_JUDGEMENTS[name](cdf).fillna(False).astype(bool)


def judge_at(df: pd.DataFrame, idx: int = -1) -> dict:
    """指定列（canonical 列序，idx 可負）的全部判定：True/False/None。

    None＝資料不足無法判定（缺欄/NaN/交叉缺 prev），顯示層應標
    「資料不足」，不得當成未觸發或以預設值代替。
    """
    cdf = canonical_frame(df)
    if len(cdf) == 0:
        return {name: None for name in ALL_JUDGEMENTS}
    pos = idx if idx >= 0 else len(cdf) + idx
    if pos < 0 or pos >= len(cdf):
        raise IndexError(f"judge_at idx {idx} out of range for {len(cdf)} rows")
    out = {}
    for name, fn in ALL_JUDGEMENTS.items():
        if not bool(_known_mask(cdf, name).iloc[pos]):
            out[name] = None
        else:
            out[name] = bool(fn(cdf).fillna(False).iloc[pos])
    return out


def latest_judgement(df: pd.DataFrame) -> dict:
    return judge_at(df, -1)


def evaluate_conditions(df: pd.DataFrame, selected) -> pd.DataFrame:
    """回傳每個條件的布林序列與 AND 合併結果（canonical 列序）。

    注意：交叉類條件需要 prev 列，呼叫端應傳完整歷史再截取顯示
    區間；只傳截斷視窗會讓視窗首列的交叉被誤判未觸發。
    """
    cdf = canonical_frame(df)
    date_col = _first_col(cdf, "date")
    out = pd.DataFrame({"date": date_col.values if date_col is not None
                        else [None] * len(cdf)})
    for name in selected:
        if name in CONDITIONS:
            out[name] = CONDITIONS[name](cdf).fillna(False).astype(bool).values
    cols = [c for c in out.columns if c != "date"]
    out["全部成立"] = out[cols].all(axis=1) if cols else False
    return out


def latest_status(df: pd.DataFrame) -> dict:
    """13 條件最新一日布林狀態（未知＝False，與 judge_at 同源）。"""
    judged = latest_judgement(df)
    return {name: bool(judged.get(name)) for name in CONDITIONS}
