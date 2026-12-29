"""engines/ui_stock_tail.py — 個股頁尾段區塊（v2.9.98 拆分）。

自 ui_stock_workspace.render_stock_workspace 尾段抽出依賴最少、
自成一體的兩個 expander：季節循環分析與新聞情緒中心，行為不變。
st 與依賴由呼叫端注入；consensus 為共識儀表板結果，未產生時傳
None（原地以 NameError 分支顯示同一文案）。呼叫端以
_ensure_fresh_module／LOGIC_VERSION 守衛載入，防雲端熱重載舊模組。
"""

LOGIC_VERSION = 98


def render_stock_tail(st, *, ticker, seasonality_engine, news_engine,
                      name_engine, get_state, set_state, df_display,
                      display_count, display_text, format_metric_value,
                      logger, consensus=None):
    with st.expander("📅 季節循環分析 (Seasonality) — 需額外抓取10年歷史資料，點擊展開後執行"):
        st.caption(
            "⚠️ 這裡只統計「月份別歷史報酬」，不做除權息行情/選舉行情等需要額外事件資料源的分析；"
            "樣本數很小（10年資料每個月份也只有約10個獨立觀察值），任何規律都可能只是雜訊，"
            "不是穩定可複製的效應，僅供參考，不能單獨依此做進出場決策。"
        )
        if st.button("📅 執行季節循環分析（抓取10年歷史資料）", key="seasonality_btn"):
            with st.spinner("抓取長天期歷史資料並計算月份統計中..."):
                try:
                    set_state("seasonality_report", ticker, seasonality_engine.build_seasonality_report(ticker))
                except Exception as e:
                    set_state("seasonality_report", ticker, {"status": "unavailable", "message": f"⚠️ 季節循環分析時發生錯誤：{e}"})

        seasonality_report = get_state("seasonality_report", ticker)
        if seasonality_report:
            if seasonality_report.get("status") != "ok":
                st.warning(seasonality_report.get("message", "⚠️ 季節性分析暫時無法使用。"))
            else:
                st.caption(f"共涵蓋約 {seasonality_report['years_covered']} 個曆年的歷史資料。")
                st.dataframe(df_display(seasonality_report["monthly_table"]), width="stretch", hide_index=True)
                for f in seasonality_report["flags"]:
                    st.markdown(f"- {f}")

    # ==========================================
    # 📰 新聞情緒中心（Phase 1+2，v2.9.12 新增）
    # ==========================================
    # ⚠️ 說明：來源是 Google 新聞 RSS（免費/免金鑰），情緒判斷是分層
    # 加權關鍵字（Tier1硬資訊權重2／Tier2軟敘述權重1）+ 時間衰減，
    # 不是語意理解，詳細範圍與限制見 news_engine class docstring。
    # 這裡刻意「不」把新聞情緒併入七層評分或AI總分，只單獨呈現，
    # 由使用者自行跟技術面/籌碼面/基本面交叉判斷，理由見達人視角提醒。
    # Phase 2：AI摘要（規則式baseline，可選接LLM）、概念股關聯、
    # 與技術面共振檢查（用DecisionEngine既有的評分換算成星等）。
    with st.expander("📰 新聞情緒中心 — 資料源：Google新聞RSS，規則式情緒分析（免費，非LLM）"):
        st.caption(
            "⚠️ 新聞情緒是落後或同步指標，不是獨立的進出場訊號，"
            "規則式關鍵字判讀無法理解反諷、條件句或「利多出盡」這類語境，"
            "僅供輔助參考，不構成投資建議。"
        )
        if st.button("📰 抓取最新相關新聞並分析情緒", key="news_btn"):
            with st.spinner("抓取新聞並進行情緒分析中..."):
                try:
                    _news_stock_name = name_engine.get_name(ticker)
                    set_state(
                        "news_report", ticker,
                        news_engine.get_news_with_sentiment(ticker, name=_news_stock_name),
                    )
                except Exception as e:
                    set_state(
                        "news_report", ticker,
                        {"status": "error", "error": f"⚠️ 新聞抓取時發生錯誤：{e}", "items": []},
                    )

        news_report = get_state("news_report", ticker)
        if news_report:
            if news_report.get("status") == "error":
                st.error(news_report.get("error", "⚠️ 新聞暫時無法使用。"))
            elif news_report.get("status") == "empty" or not news_report.get("items"):
                st.info("目前查無相關新聞（可能是搜尋關鍵字沒有命中，或近期確實沒有報導）。")
            else:
                stats = news_report["summary_stats"]
                vol = news_report.get("volume_change", {})

                st.caption(
                    f"共抓到 {display_count(stats.get('total'))} 篇原始報導，事件去重後為 {display_count(stats.get('unique_events'))} 則獨立事件"
                    "（同一事件被多家媒體轉載只算一次，避免情緒分數被灌水）。"
                )
                n_col1, n_col2, n_col3 = st.columns(3)
                n_col1.metric("整體新聞偏向（加權，去重後）", stats["overall_bias"],
                              f"加權分數 {stats['weighted_bias_score']}")
                n_col2.metric("利多／利空／中性（去重後事件數）",
                              f"{stats['bullish']} / {stats['bearish']} / {stats['neutral']}")
                trend_label = {"increase": "📈 較上次增加", "decrease": "📉 較上次減少",
                                "flat": "→ 與上次持平", "unknown": "（首次查詢，無比較基準）"}
                n_col3.metric("新聞量變化（原始篇數）", trend_label.get(vol.get("trend"), "—"))

                ai_summary = news_report.get("ai_summary", {})
                _stars = ai_summary.get("stars", 1)
                st.markdown("**📋 AI摘要**")
                st.write(f"{'★' * _stars}{'☆' * (5 - _stars)}　整體評價：{display_text(ai_summary.get('label'), missing='資料不足')}")
                for b in ai_summary.get("bullets", []):
                    st.markdown(f"- {b}")
                st.caption(
                    f"摘要方式: {'LLM' if ai_summary.get('method') == 'llm' else '規則式（統計高頻事件標籤，非語意摘要）'}"
                )

                # 新聞 × 技術面 共振檢查：技術面星等用上方「共識儀表板」
                # (consensus) 的偏多維度比例粗略換算，需要使用者已經跑過
                # 主分析流程才會有 consensus 這個變數，沒有就跳過不硬湊。
                if consensus is None:
                    # 原呼叫端 consensus 未產生時以 NameError 走此分支；
                    # 拆分後改由呼叫端傳 None，顯示文案不變。
                    st.caption("ℹ️ 尚未產生「共識儀表板」結果，暫時無法做新聞×技術面共振檢查。")
                else:
                    try:
                        _tech_stars = max(1, min(5, round(1 + 4 * (consensus['bullish_count'] / max(consensus['total_dims'], 1)))))
                        _resonance = news_engine.compute_resonance(_stars, _tech_stars)
                        st.markdown("**🔗 新聞 × 技術面 共振檢查**")
                        st.caption(
                            f"新聞面 {'★' * _stars} ／ 技術面(共識儀表板換算) {'★' * _tech_stars}"
                        )
                        st.info(_resonance["message"])
                    except (KeyError, TypeError, ValueError):
                        logger.exception('suppressed exception in %s', __name__)

                st.markdown("**達人視角提醒**")
                for note in news_report.get("investor_notes", []):
                    st.caption(f"• {note}")

                st.markdown("---")
                icon_map = {"bullish": "🟢", "bearish": "🔴", "neutral": "🟡"}
                for item in news_report["items"]:
                    if not item.get("is_representative", True):
                        continue  # 非代表新聞（同事件的重複報導）預設收起不重複列出
                    sentiment = item["sentiment"]
                    icon = icon_map.get(sentiment["label"], "🟡")
                    method_label = "LLM" if sentiment.get("method") == "llm" else "規則式"
                    st.markdown(f"{icon} **{item['title']}**")
                    tag_str = "、".join(item.get("event_tags", [])) or "無"
                    dup_note = f"，另有 {item['duplicate_count']} 篇媒體報導同一事件（已合併計分，不重複列出）" if item.get("duplicate_count") else ""
                    conf = item.get("event_confidence") or {}
                    conf_note = f" · 事件可信度: {display_text(conf.get('level'))}（{display_count(conf.get('source_count'))}家獨立來源)" if conf else ""
                    st.caption(
                        f"{display_text(item.get('source'), missing='來源未知')}（可信度權重{format_metric_value(item.get('source_weight'), decimals=2)}） · {display_text(item.get('published'), missing='日期未知')} · "
                        f"分析方式: {method_label} · 標籤: {tag_str}{dup_note}{conf_note}"
                    )
                    if item.get("related_concepts"):
                        concept_str = "、".join(
                            f"{c['name']}({c['code']}) {'★' * c['stars']}"
                            for c in item["related_concepts"][:5]
                        )
                        st.caption(f"📌 可能受影響個股（示範性對照表，非投資建議）: {concept_str}")
                    if item.get("link"):
                        st.caption(f"[原文連結]({item['link']})")
