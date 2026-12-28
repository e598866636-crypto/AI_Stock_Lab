"""engines/ui_stock_insider.py — 個股董監設質區塊（v2.9.88 拆分第一步）。

自 ui_stock_workspace.render_stock_workspace（約 1,700 行）抽出董監事／
大股東持股與設質 expander，行為不變；摘要指名最高設質來源列。
"""

LOGIC_VERSION = 93


def render_insider_section(st, *, ticker, chip_engine, get_state, set_state,
                           df_display, format_metric_value):
    with st.expander("🏛️ 董監事／大股東持股與設質分析 — 資料源：證交所董監持股開放資料，僅支援上市股票"):
        st.caption(
            "⚠️ 只支援上市股票（上櫃另有不同資料檔案，尚未驗證，暫不支援），每月更新一次，"
            "反映申報當下持股，不是即時資料；設質比例高不代表一定有問題，需搭配其他資訊綜合判斷，不構成投資建議。"
        )
        if st.button("🏛️ 查詢董監事持股與設質狀況（抓取證交所開放資料）", key="insider_btn"):
            with st.spinner("下載並解析董監事持股資料中（全市場單一檔案，第一次查詢較慢）..."):
                try:
                    set_state("insider_report", ticker, chip_engine.get_insider_holdings(ticker))
                except (OSError, ValueError, KeyError) as e:
                    set_state("insider_report", ticker,
                              {"status": "unavailable",
                               "message": f"⚠️ 董監事持股資料查詢時發生錯誤：{type(e).__name__}: {e}"})

        insider_report = get_state("insider_report", ticker)
        if insider_report:
            if insider_report.get("status") != "ok":
                st.warning(insider_report.get("message", "⚠️ 董監事持股資料暫時無法使用。"))
            else:
                in_col1, in_col2 = st.columns(2)
                in_col1.metric("資料年月", insider_report["data_month"])
                pledge_display = format_metric_value(
                    insider_report.get("max_pledge_pct"), suffix="%", decimals=1)
                in_col2.metric("最高設質比例（個人/關係人較高者）", pledge_display)
                src = insider_report.get("max_pledge_source")
                if src:
                    st.caption(f"最高值來源：{src['title']} {src['name']}・{src['kind']}設質 "
                               f"{src['pct']:.2f}%（明細已依設質比例由高至低排序，首列即來源）")
                st.dataframe(df_display(insider_report["detail"]),
                             width="stretch", hide_index=True)
                for f in insider_report["flags"]:
                    st.markdown(f"- {f}")
                if not insider_report["high_pledge_table"].empty:
                    st.markdown("**⚠️ 個人或關係人設質比例超過50%的內部人**")
                    st.dataframe(df_display(insider_report["high_pledge_table"]),
                                 width="stretch", hide_index=True)
