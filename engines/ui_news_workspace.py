"""engines/ui_news_workspace.py — 新聞監測（自選股）工作區渲染（v2.9.69 app.py 拆分第二步）。

自 app.py 抽離，行為不變：彙總 watchlist_status 自選股新聞篇數/情緒
與當日重點主題。st 與 NewsEngine 由呼叫端注入，避免模組層綁定。
"""
import pandas as pd

from engines.ui_display_sanitize import sanitize_dataframe_for_display

LOGIC_VERSION = 89


def render_news_workspace(st, news_engine, news_center_btn: bool) -> None:
    if news_center_btn:
        with st.spinner("查詢自選股清單並逐檔抓取新聞中（股數多時較久，已使用快取加速）..."):
            try:
                overview = news_engine.get_watchlist_news_overview()
                codes = [row["code"] for row in overview]
                daily_summary = news_engine.build_daily_market_summary(codes) if codes else None
                st.session_state["watchlist_news_overview"] = overview
                st.session_state["watchlist_daily_summary"] = daily_summary
            except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as e:
                st.session_state["watchlist_news_overview"] = None
                st.session_state["watchlist_daily_summary"] = None
                st.error(f"⚠️ 自選股新聞查詢時發生錯誤：{e}")

    overview = st.session_state.get("watchlist_news_overview")
    daily_summary = st.session_state.get("watchlist_daily_summary")

    if overview is None:
        st.info("👈 請在左側點擊「📰 更新自選股新聞總覽」。")
    elif not overview:
        st.info("目前資料庫裡沒有任何自選股狀態紀錄（在「🔍 個股分析」的交易日誌功能標記過的股票才會出現在這裡）。")
    else:
        st.markdown("## 📰 新聞監測（自選股）")

        if daily_summary:
            d_col1, d_col2 = st.columns(2)
            d_col1.metric("今日市場情緒（彙總自選股）", daily_summary["market_bias"],
                          f"加權分數 {daily_summary['market_weighted_bias_score']} · {'★' * daily_summary['market_stars']}")
            d_col2.metric("涵蓋股票數", len(daily_summary["per_stock"]))

            st.markdown("**市場重點主題**")
            for b in daily_summary["bullets"]:
                st.markdown(f"- {b}")
            st.caption("⚠️ 這是彙總你自選股清單新聞的統計結果，不是大盤或國際總經新聞摘要，範圍請見上方說明。")
            st.markdown("---")

        st.markdown("**各股新聞篇數與情緒**")
        overview_df = pd.DataFrame(overview)
        if not overview_df.empty:
            overview_df["stars"] = overview_df["stars"].apply(lambda s: "★" * s + "☆" * (5 - s))
            overview_df = overview_df.rename(columns={
                "code": "代碼", "name": "名稱", "total": "新聞篇數",
                "overall_bias": "整體偏向", "stars": "星等",
            })
            st.dataframe(sanitize_dataframe_for_display(overview_df), width="stretch", hide_index=True)
