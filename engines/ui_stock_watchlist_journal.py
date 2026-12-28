# -*- coding: utf-8 -*-
"""個股工作區拆分第二步（v2.9.90）：自選狀態機＋交易日誌頁籤區塊。

自 ui_stock_workspace.render_stock_workspace 抽離，行為不變；
st／DatabaseEngine／df_display 由呼叫端注入。
"""
LOGIC_VERSION = 90


def render_watchlist_journal(st, *, ticker, DatabaseEngine, df_display):
    # ==========================================
    # 📋 Watchlist 狀態機 (v2.9.10 新增，v2.9.11 擴充部位欄位)
    # ==========================================
    # ⚠️ 這是「使用者手動標記」的追蹤工具，不會自動幫你判斷該不該換狀態，
    # 也不會自動幫你算/改進場價、股數、參考停損價，見 db_engine.py 的誠實
    # 範圍界定說明。狀態與部位資訊會存進本機 SQLite，跨 session 持久保存。
    _wl_current = DatabaseEngine.get_watchlist_status(ticker)
    wl_col1, wl_col2, wl_col3 = st.columns([1, 2, 1])
    with wl_col1:
        _wl_status_text = _wl_current['status'] if _wl_current else "（尚未追蹤）"
        st.metric("📋 追蹤狀態", _wl_status_text)
        if _wl_current and _wl_current.get('entry_price'):
            st.caption(
                f"進場價 {_wl_current['entry_price']:.2f} × {_wl_current.get('shares') or 0:.0f}股"
                + (f"　目前參考停損 {_wl_current['current_stop']:.2f}" if _wl_current.get('current_stop') else "")
            )
    with wl_col2:
        _wl_options = DatabaseEngine.WATCHLIST_STATES
        _wl_default_idx = _wl_options.index(_wl_current['status']) if _wl_current and _wl_current['status'] in _wl_options else 0
        wl_new_status = st.selectbox("切換狀態", _wl_options, index=_wl_default_idx, key=f"wl_select_{ticker}")
        wl_note = st.text_input("備註（選填）", value=_wl_current.get('note', '') if _wl_current else '', key=f"wl_note_{ticker}")
        with st.expander("部位資訊（選填，未填則沿用原本紀錄）"):
            wl_pos_col1, wl_pos_col2, wl_pos_col3 = st.columns(3)
            wl_entry_price = wl_pos_col1.number_input(
                "進場價", min_value=0.0, value=float(_wl_current.get('entry_price') or 0.0) if _wl_current else 0.0,
                key=f"wl_entry_{ticker}")
            wl_shares = wl_pos_col2.number_input(
                "股數", min_value=0.0, value=float(_wl_current.get('shares') or 0.0) if _wl_current else 0.0,
                key=f"wl_shares_{ticker}")
            wl_stop = wl_pos_col3.number_input(
                "目前參考停損價", min_value=0.0, value=float(_wl_current.get('current_stop') or 0.0) if _wl_current else 0.0,
                key=f"wl_stop_{ticker}")
    with wl_col3:
        st.markdown("&nbsp;")
        if st.button("更新狀態", key=f"wl_update_{ticker}"):
            _wl_result = DatabaseEngine.set_watchlist_status(
                ticker, wl_new_status, note=wl_note or None,
                entry_price=wl_entry_price or None, shares=wl_shares or None, current_stop=wl_stop or None,
            )
            if _wl_result["status"] == "ok":
                st.success(f"已更新為「{wl_new_status}」")
                st.rerun()
            else:
                st.error(_wl_result["message"])
    with st.expander("📜 狀態變化歷史"):
        _wl_hist = DatabaseEngine.get_watchlist_history(ticker)
        if _wl_hist.empty:
            st.caption("尚無歷史紀錄。")
        else:
            st.dataframe(df_display(_wl_hist), width="stretch", hide_index=True)

    # ==========================================
    # 📔 交易日誌 (Trade Journal) — v2.9.11 新增
    # ==========================================
    # ⚠️ 這裡記錄的是「使用者自己輸入的實際成交」，用來計算真實勝率/
    # 期望值——跟下方 BacktestEngine 的歷史模擬是兩回事，刻意分開
    # 呈現，不會混為一談，見 db_engine.py 的說明。
    with st.expander("📔 交易日誌（記錄實際成交，計算真實績效）"):
        st.caption("⚠️ 這裡的統計只反映你自己輸入的實際交易，不是回測模擬；請只填寫真的成交過的價格與股數。")
        tj_tab1, tj_tab2 = st.tabs(["新增交易", "歷史紀錄與統計"])
        with tj_tab1:
            tj_mode = st.radio("動作", ["記錄新進場", "登記出場"], horizontal=True, key=f"tj_mode_{ticker}")
            if tj_mode == "記錄新進場":
                tj_c1, tj_c2, tj_c3 = st.columns(3)
                tj_entry_date = tj_c1.date_input("進場日期", key=f"tj_entry_date_{ticker}")
                tj_entry_price = tj_c2.number_input("進場價", min_value=0.0, key=f"tj_entry_price_{ticker}")
                tj_shares = tj_c3.number_input("股數", min_value=0.0, key=f"tj_shares_{ticker}")
                tj_strategy = st.text_input("策略標籤（選填，例如 VCP / CANSLIM）", key=f"tj_strategy_{ticker}")
                tj_note = st.text_input("備註（選填）", key=f"tj_journal_note_{ticker}")
                if st.button("送出進場紀錄", key=f"tj_submit_entry_{ticker}"):
                    if tj_entry_price <= 0 or tj_shares <= 0:
                        st.error("⚠️ 進場價與股數需大於0。")
                    else:
                        _tj_res = DatabaseEngine.log_trade_entry(
                            ticker, str(tj_entry_date), tj_entry_price, tj_shares,
                            strategy_tag=tj_strategy or None, note=tj_note or None,
                        )
                        st.success(f"已記錄，交易編號 #{_tj_res['trade_id']}")
                        st.rerun()
            else:
                _tj_open = DatabaseEngine.get_trade_journal(ticker=ticker)
                _tj_open = _tj_open[_tj_open["exit_price"].isna()] if not _tj_open.empty else _tj_open
                if _tj_open.empty:
                    st.caption("目前沒有進行中（尚未登記出場）的交易。")
                else:
                    _tj_id_options = {
                        f"#{r['id']} - {r['entry_date']} 進場 {r['entry_price']:.2f} × {r['shares']:.0f}股": r['id']
                        for _, r in _tj_open.iterrows()
                    }
                    tj_pick = st.selectbox("選擇要登記出場的交易", list(_tj_id_options.keys()), key=f"tj_pick_{ticker}")
                    tj_ec1, tj_ec2 = st.columns(2)
                    tj_exit_date = tj_ec1.date_input("出場日期", key=f"tj_exit_date_{ticker}")
                    tj_exit_price = tj_ec2.number_input("出場價", min_value=0.0, key=f"tj_exit_price_{ticker}")
                    if st.button("送出出場紀錄", key=f"tj_submit_exit_{ticker}"):
                        if tj_exit_price <= 0:
                            st.error("⚠️ 出場價需大於0。")
                        else:
                            DatabaseEngine.log_trade_exit(_tj_id_options[tj_pick], str(tj_exit_date), tj_exit_price)
                            st.success("已登記出場")
                            st.rerun()
        with tj_tab2:
            _tj_hist = DatabaseEngine.get_trade_journal(ticker=ticker)
            if _tj_hist.empty:
                st.caption("尚無交易紀錄。")
            else:
                st.dataframe(df_display(_tj_hist), width="stretch", hide_index=True)
                _tj_stats = DatabaseEngine.compute_journal_stats(ticker=ticker)
                if _tj_stats.get("status") == "ok":
                    tjs1, tjs2, tjs3, tjs4 = st.columns(4)
                    tjs1.metric("真實勝率", f"{_tj_stats['win_rate_pct']:.1f}%")
                    tjs2.metric("平均獲利", f"{_tj_stats['avg_win_pct']:.2f}%")
                    tjs3.metric("平均虧損", f"{_tj_stats['avg_loss_pct']:.2f}%")
                    tjs4.metric("期望值", f"{_tj_stats['expectancy_pct']:.2f}%")
                    if "low_sample_warning" in _tj_stats:
                        st.warning(_tj_stats["low_sample_warning"])

