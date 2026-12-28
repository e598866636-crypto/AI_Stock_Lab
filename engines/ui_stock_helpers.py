"""個股輔助純函數（v2.9.91 拆分第三步）。"""
LOGIC_VERSION = 91

def close_date_notice(close_date, expected_date, is_intraday_estimate=False):
    """個股最新收盤日期核對（v2.9.78，純函數）。

    回傳 (kind, message)：盤中估計K／落後應有收盤日／日期不一致／
    已收盤達標／無法核對。收盤價旁必須明示日期與口徑，不讓估計值
    或舊收盤冒充最新已收盤價。
    """
    close = str(close_date)[:10] if close_date else None
    if not close or close in ("日期未知", "nan", "None", "NaT"):
        return "unknown", "⚠️ 最新日K日期未知，收盤價日期無法核對，請先同步資料。"
    expected = str(expected_date)[:10] if expected_date else None
    if is_intraday_estimate:
        return ("intraday_estimate",
                f"⚠️ 最新日K {close} 為盤中估計K（尚未收盤）：上方「最新收盤價」"
                f"是盤中估計值、非已收盤定版；應有收盤日 {expected or '未知'}。")
    if not expected:
        return ("unknown",
                f"ℹ️ 最新收盤日 {close}；應有收盤日無法取得，未能核對是否落後。")
    if close == expected:
        return "closed", f"✅ 最新收盤日 {close}＝應有收盤日（已收盤定版）。"
    if close < expected:
        return ("lagging",
                f"⚠️ 最新收盤日 {close} 落後應有收盤日 {expected}：上方收盤價"
                "不是最近一個已收盤交易日的價格，請先同步資料再判讀。")
    return ("mismatch",
            f"⚠️ 最新日K日期 {close} 晚於應有收盤日 {expected} 且未標盤中估計："
            "可能是盤中估計K或未來日期異常，上方價格不得當已收盤價。")


def compute_rs_universe(data_engine, indicator_engine, rs_engine, watchlist):
    """RS 原始分與相對成交量宇宙（純函數，供快取包裝與測試）。

    逐檔失敗跳過該檔（不編造）；回傳 (rs_raw dict, rvol dict)。
    """
    import pandas as _pd
    rs_raw = {}
    rvol_raw = {}
    for _t in watchlist:
        try:
            _udf = data_engine.get_stock_data(_t, use_cache=True, max_age_hours=6)
            _raw = rs_engine.compute_raw_score(_udf)
            if _raw.get('status') == 'ok':
                rs_raw[_t] = _raw['raw_score']
            _udf_ind = indicator_engine.add_indicators(_udf)
            if 'rvol' in _udf_ind.columns and _pd.notna(_udf_ind['rvol'].iloc[-1]):
                rvol_raw[_t] = float(_udf_ind['rvol'].iloc[-1])
        except (KeyError, IndexError, TypeError, ValueError, AttributeError, RuntimeError, OSError):
            continue
    return rs_raw, rvol_raw


