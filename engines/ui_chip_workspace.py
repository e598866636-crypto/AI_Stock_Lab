"""engines/ui_chip_workspace.py — 籌碼中心盤後報告／法人連續買賣超渲染
（v2.9.80 app.py 拆分第十步，收尾）。

自 app.py 抽離，行為不變：盤後籌碼報告卡片與歷史、法人連續
買賣超統計與篩選。st、mode 與相依物件由呼叫端注入；app.py 以
_ensure_fresh_module／LOGIC_VERSION 守衛載入，防雲端熱重載舊模組
ImportError。籌碼分析頁籤仍在 app.py（ChipFlowEngine 逐日累積）。
"""

LOGIC_VERSION = 92  # v2.9.82 儀表板四圖＋近10日表＋類股pp


def render_chip_workspace(st, *, mode, deps) -> None:
    _db_cache_signature = deps['_db_cache_signature']
    _df_display = deps['_df_display']
    _notice_disposal_caption = deps['_notice_disposal_caption']
    _notice_disposal_data = deps['_notice_disposal_data']
    _stale_done = deps['_stale_done']
    _stale_guard = deps['_stale_guard']
    _streak_summary_cached = deps['_streak_summary_cached']
    os = deps['os']
    if mode == "📰 盤後籌碼報告":
        from engines.chip_report import (RETAIL_CALIBER, SECTOR_GROUP_CALIBER,
                                       chip_history_series, chip_history_table,
                                       latest_chip_report, load_chip_history,
                                       save_chip_history, sector_share_deltas)
        st.markdown("### 📰 籌碼中心・盤後報告")
        st.caption("TWSE/TAIFEX 官方公開資料計算，紅漲綠跌；查不到的項目標示缺項，不編造。"
                   "狀態描述，非買賣建議。")
        @st.cache_data(ttl=1800, show_spinner="抓取官方盤後籌碼…")
        def _chip_report_cached():
            return latest_chip_report()
        if st.button("🔄 更新籌碼報告", key="chip_report_refresh"):
            _chip_report_cached.clear()
        _rep = _chip_report_cached()  # cache_data ttl=1800：切換頁籤不重抓官方資料
        st.caption(f"資料日期：{_rep.get('date') or '缺項'}｜來源：{_rep.get('sources') or '缺項'}")
        def _card(label, value, pct=None):
            color = "#FF6B6B" if (pct or 0) > 0 else "#2DD4BF" if (pct or 0) < 0 else "inherit"
            sub = f"<div style='color:{color}'>{pct:+.2f}%</div>" if pct is not None else ""
            return (f"<div style='border:1px solid #22314d;border-radius:12px;padding:12px'>"
                    f"<div style='opacity:.7;font-size:.85em'>{label}</div>"
                    f"<div style='font-size:1.35em;font-weight:700'>{value}</div>{sub}</div>")
        _idx = _rep.get("indices") or {}
        _cols = st.columns(5)
        for _c, (_k, _lab) in zip(_cols, [("taiex", "加權"), ("otc", "櫃買"),
                                          ("electronics", "電子"), ("financial", "金融")]):
            _v = _idx.get(_k)
            _c.markdown(_card(_lab, f"{_v['close']:,.2f}" if _v else "缺項",
                              _v["pct"] if _v else None), unsafe_allow_html=True)
        _fut = _rep.get("futures") or {}
        _cols[4].markdown(_card("台指期 / 期現價差",
                                f"{_fut.get('close','缺項')} / {_fut.get('basis','缺項')}",
                                _fut.get("pct")), unsafe_allow_html=True)
        _cash, _ifut = _rep.get("inst_cash") or {}, _rep.get("inst_futures") or {}
        _cash_otc = _rep.get("inst_cash_otc") or {}
        _cash_all = _rep.get("inst_cash_combined") or {}
        st.markdown("#### 三大法人期現貨（現貨上市/上櫃分列）")
        def _yi(v):
            return v if v is not None else "缺項"
        st.dataframe(_df_display([{"法人": n, "上市現貨(億)": _yi(_cash.get(k)),
                       "上櫃現貨(億)": _yi(_cash_otc.get(k)),
                       "上市+上櫃(億)": _yi(_cash_all.get(k)),
                       "期貨淨部位(口)": _yi(_ifut.get(k))}
                      for k, n in [("foreign", "外資"), ("trust", "投信"), ("dealer", "自營商")]]),
                     width="stretch", hide_index=True)
        def _yi_txt(v):
            return f"{v:+,.2f} 億" if v is not None else "缺項"
        st.caption(f"合計現貨：上市 {_yi_txt(_cash.get('total'))}｜上櫃 {_yi_txt(_cash_otc.get('total'))}"
                   f"｜上市+上櫃 {_yi_txt(_cash_all.get('total'))}｜成交金額："
                   f"{_rep.get('turnover_yi'):,.2f} 億（{_rep.get('turnover_note', '上市')}）"
                   if _rep.get('turnover_yi') is not None else
                   f"｜上市+上櫃 {_yi_txt(_cash_all.get('total'))}｜成交金額：缺項")
        st.caption("期貨淨部位口徑：TAIFEX 三大法人臺股期貨（TXF）未平倉多空淨額（口）；"
                   "投信淨多單與外資淨空單量級接近屬官方統計原值，非欄位誤植。")
        st.caption("口徑：" + str(_rep.get("inst_cash_caliber") or
                   "上市=TWSE BFI82U、上櫃=TPEx 彙總、合計=上市+上櫃；官方可能事後修正。"))
        _ret = _rep.get("retail") or {}
        _cols = st.columns(4)
        for _c, _lab, _val in zip(_cols, ["小台散戶指標", "微台散戶指標", "PC ratio（未平倉）", "VIX"],
                                  [_ret.get("mtx"), _ret.get("tmf"), _rep.get("pc_ratio"),
                                   _rep.get("vix")]):
            _suffix = "" if _lab == "VIX" else "%"  # PC ratio 此值為未平倉比，非成交量比
            _c.markdown(_card(_lab, f"{_val}{_suffix}" if _val is not None else "缺項"),
                        unsafe_allow_html=True)
        st.caption(f"PC ratio 口徑：{_rep.get('pc_ratio_caliber', 'TXO 所有月份 Put/Call 未平倉比')}")
        st.caption(f"散戶口徑：{RETAIL_CALIBER}")
        _lt = _rep.get("large_traders") or {}
        st.markdown("#### 大額交易人（台指期，所有月份合計）")
        if _lt:
            _lc = st.columns(2)
            _lc[0].markdown(_card("前五大淨部位(口)", f"{_lt.get('top5_net'):,}"
                                  if _lt.get("top5_net") is not None else "缺項"),
                            unsafe_allow_html=True)
            _lc[1].markdown(_card("前十大淨部位(口)", f"{_lt.get('top10_net'):,}"
                                  if _lt.get("top10_net") is not None else "缺項"),
                            unsafe_allow_html=True)
            if _lt.get("scope"):
                st.caption(str(_lt["scope"]))
        else:
            st.info("大額交易人缺項（官方資料未取得）。")
        st.markdown("#### 類股資金占比（較前5日平均 pp）")
        if _rep.get("sectors"):
            _prior_hist = load_chip_history()
            st.dataframe(_df_display(sector_share_deltas(
                _rep["sectors"], _prior_hist, report_date=_rep.get("date"))),
                width="stretch", hide_index=True)
            st.caption(SECTOR_GROUP_CALIBER + "；歷史未滿 5 日的類股 pp 明示缺項，不估計。")
        else:
            st.info("類股占比缺項（官方資料未取得）。")
        if _rep.get("missing"):
            _reasons = _rep.get("missing_reasons") or {}
            st.warning("缺項（不編造）：" + "、".join(
                f"{m}（{_reasons[m]}）" if _reasons.get(m) else m
                for m in _rep["missing"]))
        try:
            save_chip_history(_rep)
            _hist = load_chip_history()
            _series = chip_history_series(_hist)
            st.markdown("#### 歷史趨勢四圖（儀表板吸收，累積中）")
            st.caption(f"歷史 { _series['days']} 個交易日"
                       f"（{(_series['dates'] or ['缺項'])[0]}～{(_series['dates'] or ['缺項'])[-1]}）；"
                       "欄位缺失保留斷點並明示有效筆數，不補值、不以 0 冒充。"
                       "儀表板實查歷史 21 筆（2026-11-26～12-24）未匯入，程式以本機累積為準。")
            _chart_cols = st.columns(2)
            for _ci, (_key, _entry) in enumerate(_series["series"].items()):
                _label = _entry["label"]
                _valid = _series["valid_counts"].get(_key, 0)
                with _chart_cols[_ci % 2]:
                    st.markdown(f"**{_label}**（有效 {_valid}/{_series['days']} 日）")
                    if _valid >= 2:
                        st.line_chart(_entry["points"], x="日期", y=_label)
                    else:
                        st.info(f"{_label} 累積中：有效 {_valid} 筆（需 ≥2 筆才畫趨勢），缺項不估計。")
            st.markdown("#### 近10日歷史表")
            _table = chip_history_table(_hist, days=10)
            if _table:
                st.dataframe(_df_display(_table), width="stretch", hide_index=True)
            else:
                st.info("近10日歷史表缺項（尚無累積歷史），不估計。")
            st.caption(f"已累積 {len(_hist)} 個交易日歷史。")
        except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as _e:
            st.caption(f"歷史累積暫無法寫入：{_e}")

    # 🔁 法人連續買賣超（v2.9.58）
    if mode == "🔁 法人連續買賣超":
        # v2.9.58：雲端熱重載可能快取舊版 streak_stats（缺 filter_streak_rows）造成 ImportError，強制 reload
        import importlib as _il_streak
        import engines.institutional as _inst_mod
        _il_streak.reload(_inst_mod)
        import engines.streak_core as _streak_core_mod
        if getattr(_streak_core_mod, "LOGIC_VERSION", 0) < 70:
            _il_streak.reload(_streak_core_mod)
        import engines.streak_stats as _streak_mod
        _il_streak.reload(_streak_mod)
        ACTORS, filter_streak_rows = _streak_mod.ACTORS, _streak_mod.filter_streak_rows
        SORT_KEYS, sort_streak_rows = _streak_mod.SORT_KEYS, _streak_mod.sort_streak_rows
        BACKFILL_DAYS = _streak_mod.BACKFILL_DAYS
        streak_summary, sync_streak_history = _streak_mod.streak_summary, _streak_mod.sync_streak_history
        st.markdown("### 🔁 籌碼中心・法人連續買賣超")
        st.caption("上市 T86＋上櫃官方明細，排除 ETF；連買/連續賣超天數與累計張數，"
                   "狀態描述，非買賣建議。")
        _actor_label = st.radio("法人別", list(ACTORS.values()), horizontal=True, key="streak_actor")
        _actor = [k for k, v in ACTORS.items() if v == _actor_label][0]
        def _streak_sync_with_progress(_label):
            _bar = st.progress(0.0, text=_label)
            def _prog(_done, _total, _cursor):
                _bar.progress(min(1.0, _done / max(1, _total)),
                              text=f"{_label}：已確認 {_done}/{_total} 個交易日（回溯至 {_cursor}）")
            _res = sync_streak_history(days=BACKFILL_DAYS, progress=_prog)
            _bar.progress(1.0, text="回補完成")
            return _res
        if st.button(f"🔄 回補/更新法人連續買賣超歷史（上限 {BACKFILL_DAYS} 交易日，首次約 5 分鐘）",
                     key="streak_sync"):
            _sync = _streak_sync_with_progress("回補官方法人明細")
            st.success(f"已存 {_sync['stored_days']} 個交易日，最新 {_sync['latest_date']}"
                       f"；缺口：{_sync['missing'] or '無'}")
        with st.spinner("計算法人連續買賣超中（快取 5 分鐘，切換頁籤不重算）…"):
            _sum = _streak_summary_cached(_actor, _db_cache_signature())
        # v2.9.62：累積未滿 BACKFILL_DAYS 也自動補齊（舊版只有完全無資料才
        # 自動回補，雲端停在 15 日永遠不補滿 40 日，長連買被截斷）。
        if ((_sum.get("stored_days") or 0) < BACKFILL_DAYS
                and not st.session_state.get("streak_auto_sync_done")
                and not os.environ.get("PYTEST_CURRENT_TEST")
                and os.environ.get("TQAI_DISABLE_STREAK_AUTO_SYNC") != "1"):
            st.session_state["streak_auto_sync_done"] = True
            st.info(f"目前累積 {_sum.get('stored_days') or 0}/{BACKFILL_DAYS} 個交易日，"
                    "自動回補中（首次約 5 分鐘，已存日期不重抓）…")
            _sync = _streak_sync_with_progress("自動回補法人連續買賣超歷史")
            st.success(f"自動回補完成：已存 {_sync['stored_days']} 個交易日，"
                       f"最新 {_sync['latest_date']}；缺口：{_sync['missing'] or '無'}")
            _sum = _streak_summary_cached(_actor, _db_cache_signature())
        if not _sum.get("latest_date"):
            st.info("尚無歷史資料，按上方按鈕回補官方法人明細後顯示。")
        else:
            _cc = _sum.get("counts") or {}
            st.caption(f"資料日期：{_sum['latest_date']}｜累積 {_sum['stored_days']}/{BACKFILL_DAYS} 個交易日"
                       f"｜追蹤普通股 {_sum.get('universe')} 檔（上市/上櫃，排除 ETF/權證）"
                       f"＝連續買超 {_cc.get('buy_total', '—')}＋連續賣超 {_cc.get('sell_total', '—')}"
                       f"＋零方向 {_cc.get('zero_total', '—')}")
            if (_sum.get("stored_days") or 0) < BACKFILL_DAYS:
                st.warning(f"歷史尚未補滿 {BACKFILL_DAYS} 日（目前 {_sum['stored_days']} 日），"
                           "連買/連續賣超天數以現有視窗計算、長天數可能被截斷；"
                           "按上方回補按鈕或重新開啟本頁自動補齊（約 5 分鐘）。")
            _c = _sum["counts"]
            st.markdown(f"連續買超 ≥3/≥5/≥10 日：{_c['buy>=3']} / {_c['buy>=5']} / {_c['buy>=10']} 檔｜"
                        f"連續賣超 ≥3/≥5/≥10 日：{_c['sell>=3']} / {_c['sell>=5']} / {_c['sell>=10']} 檔")
            _cov = _sum.get("close_coverage") or {}
            st.caption(f"5 日累計張數為近 5 個交易日法人買賣超加總；"
                       f"{_sum.get('estimate_caliber', '估計金額（以最新收盤估算）')}（萬元）"
                       f"＝5 日累計張數×最新收盤÷10，非實際成交金額。"
                       f"最新收盤覆蓋 {_cov.get('with_close', '—')}/{_cov.get('total', '—')} 檔"
                       f"（{_sum.get('close_coverage_pct', '—')}%；來源 {_sum.get('close_sources') or '—'}"
                       f"；來源日期 {_sum.get('close_source_dates') or '—'}），"
                       "缺收盤標示缺項與原因；收盤日期可能早於法人資料日期，見清單欄位。"
                       + (f"缺項來源：{_sum.get('close_missing_reasons')}" if _sum.get('close_missing_reasons') else ""))
            _fc1, _fc2, _fc3 = st.columns(3)
            _fmode = _fc1.radio("天數篩選", ["全部", "至少", "剛好"], horizontal=True,
                                key="streak_filter_mode")
            _fdays = _fc2.slider("天數", 1, BACKFILL_DAYS, 5, key="streak_filter_days",
                                 disabled=(_fmode == "全部"))
            _sort_label = _fc3.selectbox("清單排序", list(SORT_KEYS.values()),
                                         key="streak_sort_by")
            _sort_by = [k for k, v in SORT_KEYS.items() if v == _sort_label][0]
            # v2.9.59：以全體名單篩選計數（與總覽一致），清單僅顯示前 20 名
            _streak_ph = _stale_guard("streak_signature", (_actor, _fmode, _fdays, _sort_by),
                                      f"法人別 {_actor_label}、天數篩選 {_fmode} {_fdays} 日")
            _buy_all = filter_streak_rows(_sum.get("buy_all") or _sum["buy_top"], _fmode, _fdays)
            _sell_all = filter_streak_rows(_sum.get("sell_all") or _sum["sell_top"], _fmode, _fdays)
            _buy_rows = sort_streak_rows(_buy_all, _sort_by, "buy")[:20]
            _sell_rows = sort_streak_rows(_sell_all, _sort_by, "sell")[:20]
            _nd_streak = _notice_disposal_data()
            def _streak_display(_rows):
                from engines.notice_disposal import badge_for as _badge
                return [{"代號": _r.get("code"), "名稱": _r.get("name"),
                         "注意/處置": _badge(_r.get("code"), _nd_streak),
                         "方向": _r.get("direction") or "—",
                         "連續天數": _r.get("streak"),
                         "連續累計張數": _r.get("cum_lots"),
                         "當日張數": _r.get("today_lots"),
                         "5日累計張數": _r.get("cum5_lots"),
                         "5日實際天數": _r.get("cum5_days"),
                         "最新收盤": _r.get("latest_close") if _r.get("latest_close") else "缺項",
                         "估計金額（以最新收盤估算，萬元）":
                             _r.get("est_amount_5d_wan")
                             if _r.get("est_amount_5d_wan") is not None else "缺項",
                         "收盤日期": _r.get("close_date") or "缺項",
                         "收盤來源": _r.get("close_source") or (_r.get("close_missing_reason") or "缺項")} for _r in _rows]
            _label = "全部" if _fmode == "全部" else f"{_fmode} {_fdays} 日"
            st.caption(f"篩選：{_label}｜全體符合連續買超 {len(_buy_all)} 檔、連續賣超 {len(_sell_all)} 檔"
                       "（清單顯示前 20 名）")
            _l, _r = st.columns(2)
            with _l:
                st.markdown("#### 連續買超 Top")
                st.dataframe(_df_display(_streak_display(_buy_rows) or [{"說明": "無符合天數名單"}]),
                             width="stretch", hide_index=True)
            with _r:
                st.markdown("#### 連續賣超 Top")
                st.dataframe(_df_display(_streak_display(_sell_rows) or [{"說明": "無符合天數名單"}]),
                             width="stretch", hide_index=True)
            st.caption(_notice_disposal_caption(_nd_streak))
            st.markdown("#### 外資＋投信同向連續買超 ≥3 日（外資投信同向買超）")
            st.caption("排序：一致性程度＝min(外資天數, 投信天數) 由大到小，其次合計天數。")
            st.dataframe(_df_display(_sum["same_direction"] or [{"說明": "目前無符合名單"}]),
                         width="stretch", hide_index=True)
            _stale_done(_streak_ph, f"法人別 {_actor_label}、天數篩選 {_fmode} {_fdays} 日、排序 {_sort_label}")

