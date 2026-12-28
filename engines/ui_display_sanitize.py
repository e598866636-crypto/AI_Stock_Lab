"""engines/ui_display_sanitize.py — 顯示層 None/nan 清理（v2.9.70 追加 E）

根因：後端 dict/Series 的 None/NaN 經 f-string 直接插值會印出
"None"/"nan"；.get(k, "N/A") 在 key 存在但值為 None/NaN 時同樣漏出；
DataFrame 的 object 欄位混入 None/NaN/"nan" 字串時表格直接顯示。

本模組只做顯示正規化，不改後端資料與判定：
- display_text(): 任意值 -> 中文缺項文案（沿用 ui_format_helpers
  display_value，不重複實作缺值判定）。
- sanitize_dataframe_for_display(): 只清理 object/字串欄位的
  None/NaN/Inf/"nan"/"None"/"NaT"/"N/A" -> 「缺項」；數值欄位原樣
  保留（NaN 在 Streamlit 表格顯示為空白，且保留排序/格式能力），
  日期欄位 NaT 轉「缺項」字串欄。list[dict] 輸入先轉 DataFrame。
技術 JSON 稽核區（st.json）刻意保留 null，呼叫端須加註
「null＝缺項/未知」標示，不在此清理。
"""

# v2.9.71.1：供 app.py 熱重載守衛判斷模組新舊（711 = v2.9.71.1）。
LOGIC_VERSION = 711

import pandas as pd

from engines.ui_format_helpers import display_value, is_missing_display

_MISSING_STRINGS = {"", "nan", "none", "nat", "null", "<na>", "n/a", "inf", "-inf"}


def display_text(val, missing="缺項") -> str:
    """顯示字串：缺值 -> 中文文案，永不回傳 None/nan/N/A。"""
    if isinstance(val, str):
        text = val.strip()
        if text in {"—", "-"}:  # 無/不適用慣例，不改缺項
            return text
        if text.lower() in _MISSING_STRINGS:
            return missing
        return text
    return display_value(val, missing=missing)


def _clean_cell(val, missing):
    # 字串只清 nan/None/N/A 等洩漏字面；「—」/「-」/空字串是既有
    # 「無/不適用」慣例（如假突破警報「—」＝否），不得改成缺項。
    if isinstance(val, str):
        return missing if val.strip().lower() in _MISSING_STRINGS - {""} else val
    return missing if is_missing_display(val) else val


def sanitize_dataframe_for_display(data, missing="缺項"):
    """表格顯示前清理 object 欄缺值；數值欄不動。非表格輸入原樣回傳。"""
    if data is None:
        return pd.DataFrame([{"說明": missing}])
    if isinstance(data, list):
        if not data:
            return pd.DataFrame()
        data = pd.DataFrame(data)
    if not isinstance(data, pd.DataFrame):
        return data
    out = data.copy()
    for pos in range(out.shape[1]):  # 位置存取，重複欄位名也可處理
        series = out.iloc[:, pos]
        if pd.api.types.is_numeric_dtype(series) or pd.api.types.is_bool_dtype(series):
            continue
        if pd.api.types.is_datetime64_any_dtype(series):
            if series.isna().any():
                out.isetitem(pos, [missing if pd.isna(v) else v for v in series])
            continue
        out.isetitem(pos, [_clean_cell(v, missing) for v in series])
    return out
