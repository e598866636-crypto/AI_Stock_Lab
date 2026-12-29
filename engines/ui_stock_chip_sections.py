# -*- coding: utf-8 -*-
"""個股頁籌碼區塊拆分（v2.10.3）：大戶持股＋籌碼連續動能＋量價分佈。

自 ui_stock_workspace 抽出，熱重載守衛 LOGIC_VERSION=103。
"""
LOGIC_VERSION = 105


def render_volume_profile_section(st, *, df):
    """量價分佈 POC/價值區＋錨定 VWAP（日K近似口徑明示）。"""
    with st.expander("📐 量價分佈／錨定 VWAP — 本機日K計算，點擊展開"):
        from engines.volume_profile import volume_profile, anchored_vwap
        _vp = volume_profile(df.tail(120) if df is not None else None)
        if _vp["status"] != "ok":
            st.info(_vp["message"])
            return
        _c = st.columns(4)
        _c[0].metric("POC 成交量最大價", _vp["poc"])
        _c[1].metric("價值區上緣 VAH", _vp["vah"])
        _c[2].metric("價值區下緣 VAL", _vp["val"])
        _c[3].metric("價值區涵蓋%", _vp["value_area_pct"])
        st.caption(f"ℹ️ 近 {_vp['bars']} 根日K；{_vp['message']}"
                   "狀態描述，非買賣建議。")
        st.bar_chart(_vp["profile"].set_index("價格下緣")["成交量占比%"])
        for _label, _anchor in (("錨定區間低點", "swing_low"),
                                ("錨定區間高點", "swing_high")):
            _av = anchored_vwap(df, anchor=_anchor)
            if _av["status"] == "ok":
                st.caption(f"{_label}（{_av['anchor_date']}）VWAP "
                           f"{_av['vwap']}，現價偏離 {_av['deviation_pct']}%。")
            else:
                st.caption(f"{_label}：{_av['message']}")


def render_shareholding_section(st, *, ticker, chip_engine, get_state,
                                set_state, df_display, format_percent_value):
    ChipEngine = chip_engine
    _get_ticker_scoped_state, _set_ticker_scoped_state = get_state, set_state
    _df_display = df_display
    with st.expander("🏦 大戶持股／千張大戶分析 — 資料源：TDCC集保戶股權分散表，點擊展開後執行"):
        st.caption(
            "⚠️ 每週更新一次（反映集保帳戶而非實質受益人，非即時資料），"
            "「大戶」採業界慣例定義：持股1,000張以上；歷史趨勢是本系統自己逐週累積的記錄，"
            "剛開始使用時筆數會很少，屬正常現象。"
        )
        if st.button("🏦 查詢大戶持股分布（抓取TDCC開放資料）", key="shareholding_btn"):
            with st.spinner("下載並解析集保戶股權分散表中（全市場單一檔案，第一次查詢較慢）..."):
                try:
                    _set_ticker_scoped_state("shareholding_report", ticker, ChipEngine.get_shareholding_distribution(ticker))
                except Exception as e:
                    _set_ticker_scoped_state("shareholding_report", ticker, {"status": "unavailable", "message": f"⚠️ 大戶持股資料查詢時發生錯誤：{e}"})

        shareholding_report = _get_ticker_scoped_state("shareholding_report", ticker)
        if shareholding_report:
            if shareholding_report.get("status") != "ok":
                st.warning(shareholding_report.get("message", "⚠️ 大戶持股資料暫時無法使用。"))
            else:
                sh_col1, sh_col2, sh_col3 = st.columns(3)
                sh_col1.metric("資料日期", shareholding_report["date"])
                sh_col2.metric("千張大戶持股佔比",
                               format_percent_value(shareholding_report.get('large_holder_pct'),
                                                    missing="缺項（級距缺列或佔比缺值）"))
                sh_col3.metric("千張大戶人數", f"{shareholding_report['large_holder_count']:,}")

                _tiers = shareholding_report["tiers"]
                _conc = shareholding_report.get("concentration") or {}
                if _conc.get("status") != "ok":
                    # v2.10.5：舊 session 報告無 concentration key 或
                    # 比例欄空白時，現場由級距表重算，不整卡消失。
                    try:
                        from engines.shareholding_history import (
                            tier_concentration as _tc)
                        _conc = _tc(_tiers)
                    except Exception:
                        _conc = _conc or {}
                try:
                    import pandas as _pd
                    _tiers = _tiers.copy()
                    _pc = next((c for c in _tiers.columns
                                if "占集保" in str(c) and "比例" in str(c)),
                               None)
                    if _pc and "股數" in _tiers.columns:
                        _pv = _pd.to_numeric(
                            _tiers[_pc].astype(str)
                            .str.replace("%", "", regex=False)
                            .str.replace(",", "", regex=False),
                            errors="coerce")
                        if _pv.notna().sum() == 0:
                            _sh = _pd.to_numeric(
                                _tiers["股數"].astype(str)
                                .str.replace(",", "", regex=False),
                                errors="coerce")
                            if _sh[_sh > 0].sum() > 0:
                                _tiers[_pc] = (
                                    _sh / _sh[_sh > 0].sum() * 100).round(2)
                except Exception:
                    pass
                st.dataframe(_df_display(_tiers), width="stretch", hide_index=True)
                if _conc.get("status") == "ok":
                    _cc1, _cc2, _cc3 = st.columns(3)
                    _cc1.metric("級距 HHI 集中度", f"{_conc['hhi']:.4f}")
                    _cc2.metric("前三大級距累計",
                                format_percent_value(_conc.get("top3_tier_pct")))
                    _cc3.metric("散戶級距（1-5級）合計",
                                format_percent_value(_conc.get("retail_tier_pct"),
                                                     missing="缺項（無1-5級資料）"))
                    st.caption(f"ℹ️ {_conc['message']}（有效級距 {_conc['tiers_n']} 個）")
                else:
                    st.caption("ℹ️ 級距集中度不可算："
                               f"{_conc.get('message', '級距資料不足')}")
                for f in shareholding_report["flags"]:
                    st.markdown(f"- {f}")

                trend = ChipEngine.get_shareholding_trend(ticker)
                from engines.shareholding_history import summarize_change as _sh_sum
                _sh = _sh_sum(trend)
                st.caption(f"ℹ️ {_sh['message']}")
                if len(trend) >= 2:
                    st.markdown("**大戶持股佔比歷史趨勢（本系統累積記錄）**")
                    _c1, _c2 = st.columns(2)
                    _c1.metric("較前期變化（pp）", _sh["change_prev_pp"],
                               f"前期 {_sh['prev_date']}")
                    if _sh["change_4snap_pp"] is not None:
                        _c2.metric("較 4 期前變化（pp）", _sh["change_4snap_pp"],
                                   f"基準 {_sh['change_4snap_date']}")
                    st.line_chart(trend.set_index("date")["large_holder_pct"])


def render_chip_flow_section(st, *, ticker, chip_flow_engine, get_state,
                             set_state):
    ChipFlowEngine = chip_flow_engine
    _get_ticker_scoped_state, _set_ticker_scoped_state = get_state, set_state
    with st.expander("📊 籌碼連續動能（選用）— 需要全市場逐日累積資料，點擊展開後執行"):
        st.caption(
            "⚠️ 這裡直接複用籌碼中心・連續動能頁籤的全市場計算結果（同一份30天回溯資料，"
            "不會為了單一股票重新對 TWSE 逐日發送請求）。如果還沒在該頁面按過"
            "「計算全市場籌碼連續動能」，這裡會先幫你算一次（第一次查詢較慢）。"
        )
        if st.button("📊 查詢本股票的連續買賣天數（複用/計算全市場籌碼資料）", key="chip_flow_ticker_btn"):
            with st.spinner("取得全市場籌碼連續動能資料中..."):
                try:
                    _cf = st.session_state.get("chip_flow_result")
                    if not _cf or _cf.get("status") != "ok":
                        _cf = ChipFlowEngine.build_chip_flow_dashboard(lookback_days=30, top_n=20, use_cache=True)
                        st.session_state["chip_flow_result"] = _cf
                    if _cf.get("status") == "ok":
                        _inst = _cf.get("institutional_streaks_raw", {}).get(ticker)
                        _score = _cf.get("chip_score_raw", {}).get(ticker)
                        _set_ticker_scoped_state("chip_flow_report", ticker,
                                                  {"status": "ok", "as_of_date": _cf["as_of_date"],
                                                   **(_inst or {}), "chip_score": _score.get("chip_score") if _score else None,
                                                   "chip_score_breakdown": _score.get("breakdown") if _score else None})
                    else:
                        _set_ticker_scoped_state("chip_flow_report", ticker,
                                                  {"status": "unavailable", "message": _cf.get("message", "⚠️ 籌碼資料暫時無法取得。")})
                except Exception as e:
                    _set_ticker_scoped_state("chip_flow_report", ticker, {"status": "unavailable", "message": f"⚠️ 查詢時發生錯誤：{e}"})

        _chip_flow_report = _get_ticker_scoped_state("chip_flow_report", ticker)
        if _chip_flow_report:
            if _chip_flow_report.get("status") != "ok":
                st.warning(_chip_flow_report.get("message", "⚠️ 籌碼連續動能資料暫時無法使用。"))
            elif not _chip_flow_report.get("total"):
                st.info(f"「{ticker}」近期沒有三大法人買賣超的連續天數資料（可能是資料日內掛零或未上市股票）。")
            else:
                cf_c1, cf_c2, cf_c3, cf_c4 = st.columns(4)
                for col, label, key in zip(
                    [cf_c1, cf_c2, cf_c3, cf_c4], ["外資", "投信", "自營商", "三大法人合計"],
                    ["foreign", "trust", "dealer", "total"]
                ):
                    info = _chip_flow_report.get(key, {})
                    direction_label = {"buy": "連買", "sell": "連賣", "flat": "無連續"}.get(info.get("direction"), "無連續")
                    col.metric(label, f"{direction_label} {info.get('days', 0)}天")
                if _chip_flow_report.get("chip_score") is not None:
                    st.caption(f"⚠️ 籌碼評分（實驗） {_chip_flow_report['chip_score']}（主觀指定、未經回測驗證，僅供參考，不構成投資建議）")
