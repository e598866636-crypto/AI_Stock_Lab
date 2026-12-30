"""engines/ui_ranking_workspace.py — 市場排行渲染（v2.9.73 app.py 拆分第五步）。

自 app.py 抽離，行為不變：趨勢條件交集、產業地圖／產業資金熱力圖、
三大法人單日排行。st 與依賴由呼叫端注入；app.py 以
_ensure_fresh_module／LOGIC_VERSION 守衛載入，防雲端熱重載舊模組
ImportError。v2.9.73 另加排行結果條件簽章提示（舊數字不冒充新條件）。
"""
import plotly.graph_objects as fgo

LOGIC_VERSION = 126  # v2.12.3 母體對帳/一致快照取樣


def _anomaly_caption(result):
    """各榜統一異常排除計數+代號（>20標前20檔）。"""
    from engines.anomaly_filter import anomaly_tickers_label
    n = result.get("excluded_anomaly_unadjusted", 0)
    return (f"歷史未調整/異常列排除 {n} 檔"
            f"{anomaly_tickers_label(result.get('anomaly_tickers'), n)}")

def universe_caption(result, nonrep_key="excluded_nonrep"):
    """母體對帳：非代表日排除在納入之外，明示候選母體=納入+非代表日。"""
    eligible=int(result.get("eligible",0) or 0)
    nonrep=int(result.get(nonrep_key, result.get("excluded_nonrep", result.get("excluded_stale",0))) or 0)
    return (f"候選母體 {eligible+nonrep} 檔（K線≥120根、排除ETF）"
            f"＝納入 {eligible} 檔＋非代表日排除 {nonrep} 檔"
            "（非代表日在納入之外）")

MIN_BOARD_UNIVERSE = 300  # 低於此母體，空結果不可解讀為全市場


def empty_board_message(label, eligible):
    """空榜分級訊息：母體 0=資料不足（明示不可解讀）、<300=小母體
    空結果、>=300 才可稱今日無符合（非資料缺項）。"""
    try:
        n = max(0, int(eligible or 0))
    except (TypeError, ValueError):
        n = 0
    if n == 0:
        return (f"{label}：資料不足（納入母體 0 檔），空結果不可解讀為"
                "全市場無符合股票；程式自動更新將補齊歷史K線，"
                "亦可至資料管理・同步頁籤手動同步。")
    if n < MIN_BOARD_UNIVERSE:
        return (f"{label}：納入母體僅 {n} 檔（低於 {MIN_BOARD_UNIVERSE} 檔"
                "全市場門檻），目前無符合股票；母體不足，"
                "不可解讀為全市場結果。")
    return f"{label}：今日無符合股票（納入 {n} 檔，空結果、非資料缺項）。"


def board_count_label(label, total, shown):
    """榜單截斷明示：符合 X 檔、顯示 Y 檔（截斷時不可誤讀為全數）。"""
    try:
        total = max(0, int(total))
    except (TypeError, ValueError):
        total = shown
    shown = max(0, int(shown or 0))
    total = max(total, shown)
    if total > shown:
        return f"{label}（符合 {total} 檔・顯示前 {shown} 檔）"
    return f"{label}（符合 {total} 檔・全數顯示）"


VOL_RATIO_MISSING = "資料不足（量比缺）"


def board_display_frame(board):
    """顯示用榜單：量比欄缺值明示「資料不足（量比缺）」，不留空白/None；
    原始 board（CSV 下載）不動，仍為數值/空值。"""
    if board is None or getattr(board, "empty", True):
        return board
    out = board.copy()
    for col in out.columns:
        if "量比" in str(col) and out[col].isna().any():
            out[col] = out[col].astype(object).where(
                out[col].notna(), VOL_RATIO_MISSING)
    return out


def render_board_tabs(st, labels, result, df_display):
    """統一渲染快取榜單分頁：分頁標題與表上 caption 皆標符合/顯示計數。

    counts 缺失（舊模組）時以顯示列數為符合數並明示未提供截斷前總數，
    不把截斷列數冒充全數。"""
    boards = result.get("boards") or {}
    counts = result.get("counts") or {}
    eligible = result.get("eligible", 0)
    titles = []
    for key, label in labels.items():
        shown = len(boards.get(key, []))
        titles.append(board_count_label(label, counts.get(key, shown), shown)
                      if key in counts else f"{label}（顯示 {shown} 檔）")
    for tab, (key, label) in zip(st.tabs(titles), labels.items()):
        with tab:
            board = boards.get(key)
            shown = 0 if board is None else len(board)
            if key in counts:
                st.caption(board_count_label(label, counts[key], shown)
                           + "；排序取前段，截斷不代表其餘不符合。")
            else:
                st.caption(f"{label}：顯示 {shown} 檔"
                           "（來源未提供截斷前符合總數）。")
            if board is None or board.empty:
                st.info(empty_board_message(label, eligible))
            else:
                st.dataframe(df_display(board_display_frame(board)), width="stretch",
                             hide_index=True)
                st.download_button(
                    "⬇️ 下載本榜顯示列 (CSV)",
                    data=board.to_csv(index=False).encode("utf-8-sig"),
                    file_name=f"tqai_board_{key}.csv", mime="text/csv",
                    key=f"dl_board_{key}_{abs(hash(label)) % 99999}")


def render_ranking_workspace(st, *, rank_btn, rank_top_n, chip_engine,
                             stale_guard, stale_done, notice_disposal_data,
                             notice_disposal_caption, df_display,
                             render_wantgoo_links):
    st.markdown("### 🎯 趨勢條件交集（本機快取）")
    st.caption("強勢 ∩ 60日正報酬 / 弱勢 ∩ 60日負報酬，用 TQAI 自己的趨勢強度指數做交集；"
               "狀態描述、非買賣建議。已排除 ETF（含槓桿/反向），只留個股；快取檔數越多榜單越完整。")
    try:
        import importlib as _il
        import engines.trend_signals as _ts
        _il.reload(_ts)
        import os as _os
        from engines.config import DEFAULT_DB_PATH as _DBP
        from engines.db_snapshot import db_signature as _dbsig, snapshot_db_path as _snap
        _db_sig = _dbsig(_DBP)
        _db_mtime = _db_sig[0] or 0
        @st.cache_data(ttl=600, show_spinner=False)
        def _snapshot_cached(_sig, _logic):
            return _snap(_DBP, _sig)
        _snap_path = _snapshot_cached(_db_sig, LOGIC_VERSION)
        st.caption("取樣一致性：本頁趨勢與各快取榜共用同一 DB 快照"
                   f"（簽章 mtime_ns={_db_sig[0]}、size={_db_sig[1]}），"
                   "同步寫入不影響本輪母體對帳；重整頁面取新快照。")
        @st.cache_data(ttl=600, show_spinner=False)
        def scan_cached_strength(_mtime, _logic):
            return _ts.scan_cached_strength(_snap_path)
        _scan = scan_cached_strength(_db_mtime, LOGIC_VERSION)
        if not _scan.empty:
            _fresh = _ts.scan_freshness(_scan)
            (st.warning if _fresh["status"] == "stale" else st.caption)(_fresh["message"])
            _uni = getattr(_scan, "attrs", {}).get("universe") or {}
            if _uni:
                st.caption(
                    f"母體對帳：趨勢交集納入 {_uni.get('total', len(_scan))} 檔"
                    f"（K線≥80根、排除ETF、含非代表日）"
                    f"＝≥120根代表日 {_uni.get('bars_ge_120_rep','?')} 檔"
                    f"＋≥120根非代表日 {_uni.get('bars_ge_120_nonrep','?')} 檔"
                    f"＋80–119根 {_uni.get('bars_80_119','?')} 檔；"
                    "其他快取榜納入僅計≥120根代表日（非代表日在納入之外），"
                    "故趨勢與其他榜差額＝80–119根＋≥120根非代表日，"
                    "以本頁同一快照實際數值為準、非固定範例。")
        if _scan.empty:
            st.info("本機快取資料不足，先到資料管理・同步頁籤更新行情。")
        else:
            from engines.ui_presets import (FOCUS_STRATEGIES as _FOCUS,
                                             save_strategy as _save_strat,
                                             sort_filter_ranking as _sort_rank)
            with st.expander("⭐ 焦點條件清單（有資料來源者）"):
                for _f in _FOCUS:
                    st.markdown(f"- **{_f['name']}**（{_f['where']}）：{_f['desc']}")
                st.caption("分點/神秘券商/高手勝率屬付費專有資料，TQAI 無來源、不編造。")
            _rc = st.columns(3)
            _sort_by = _rc[0].selectbox("排序欄位", ["trend_score", "60日漲幅%", "收盤"],
                                        format_func=lambda v: "趨勢強度指數" if v == "trend_score" else v,
                                        key="rank_sort_by")
            _min_score = _rc[1].slider("多方趨勢強度指數門檻≥", 0, 100, 70,
                                       key="rank_min_score")
            _show_n = _rc[2].slider("顯示檔數", 5, 50, 20, key="rank_show_n")
            _sc = st.columns(2)
            _strat_name = _sc[0].text_input("策略名稱（儲存目前排序/門檻）",
                                            key="rank_strat_name")
            if _sc[1].button("💾 儲存策略", key="rank_strat_save") and _strat_name.strip():
                st.session_state["rank_strategies"] = _save_strat(
                    st.session_state.get("rank_strategies"), _strat_name,
                    {"sort_by": _sort_by, "min_score": _min_score, "show_n": _show_n})
                st.success(f"已儲存策略「{_strat_name.strip()}」（本次工作階段）")
            _saved = st.session_state.get("rank_strategies") or {}
            if _saved:
                st.caption("已存策略：" + "、".join(
                    f"{k}（{v['sort_by']}≥{v['min_score']}，前{v['show_n']}）"
                    for k, v in _saved.items()))
            _strong_all = _scan[(_scan["狀態"] == "強勢") & (_scan["60日漲幅%"] > 0)]
            _weak_all = _scan[(_scan["狀態"] == "弱勢") & (_scan["60日漲幅%"] < 0)]
            _rank_ph = stale_guard("rank_signature", (_sort_by, _min_score, _show_n),
                                    f"排序 {_sort_by}、門檻≥{_min_score}、顯示 {_show_n} 檔")
            _strong = _sort_rank(_strong_all, _sort_by, False, _min_score, _show_n)
            _weak = _sort_rank(_weak_all, _sort_by, True, None, _show_n)
            _nd_rank = notice_disposal_data()
            try:
                from engines.notice_disposal import annotate_dataframe as _annotate_nd
                _strong = _annotate_nd(_strong, "代號", _nd_rank)
                _weak = _annotate_nd(_weak, "代號", _nd_rank)
            except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError):
                pass
            st.caption(notice_disposal_caption(_nd_rank))
            _c1, _c2 = st.columns(2)
            with _c1:
                st.markdown(f"**多方條件交集（符合 {len(_strong_all)} 檔，顯示 {len(_strong)}）**")
                st.dataframe(df_display(_strong.rename(columns={"trend_score": "趨勢強度指數"})), width="stretch", hide_index=True)
            with _c2:
                st.markdown(f"**空方條件交集（符合 {len(_weak_all)} 檔，顯示 {len(_weak)}）**")
                st.dataframe(df_display(_weak.rename(columns={"trend_score": "趨勢強度指數"})), width="stretch", hide_index=True)
            stale_done(_rank_ph, f"排序 {_sort_by}、門檻≥{_min_score}、顯示 {_show_n} 檔")
    except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as _e:
        st.caption(f"趨勢條件交集暫無法產生：{_e}")
    with st.expander("🗺️ 產業地圖／產業資金熱力圖（快取成分股趨勢強弱）"):
        st.caption("依官方產業分類彙總本機快取成分股；色階＝相對指標（強勢占比/平均趨勢強度指數/交集占比/平均60日漲幅，紅=相對高、綠=相對低），絕對檔數僅格內標註不著色。成分為快取子集（排除指數/ETF/K線不足），覆蓋對帳見下方；檔數少的產業代表性有限。")
        try:
            import sqlite3 as _sq2
            _conn2 = _sq2.connect(__import__("engines.config",fromlist=["DEFAULT_DB_PATH"]).DEFAULT_DB_PATH)
            _dir = __import__("pandas").read_sql("SELECT code, industry, is_etf FROM stock_directory", _conn2)
            _cache2 = __import__("pandas").read_sql("SELECT ticker, COUNT(*) AS bars FROM stock_prices GROUP BY ticker", _conn2)
            _conn2.close()
            _scan2 = scan_cached_strength(_db_mtime, LOGIC_VERSION)
            if _scan2.empty:
                st.info("快取資料不足。")
            else:
                from engines.industry_heatmap import (build_industry_heatmap,
                                                      classify_cache_exclusions,
                                                      industry_rotation_summary)
                _cov2 = classify_cache_exclusions(_cache2, _scan2, _dir)
                _heat = build_industry_heatmap(_scan2, _dir, cache_coverage=_cov2)
                st.caption(_heat["coverage"]["note"])
                st.caption(_heat["definitions"]["strong"] + "；" + _heat["definitions"]["intersection"]
                           + "；" + _heat["definitions"]["coloring"])
                _g = _heat["agg"]
                if _g.empty:
                    st.info("產業彙總資料不足。")
                else:
                    _fig_heat = fgo.Figure(data=fgo.Heatmap(
                        z=_heat["z"], x=_heat["metrics"], y=_heat["industries"],
                        text=_heat["text"], texttemplate="%{text}",
                        colorscale=[[0, "#1a9850"], [0.5, "#ffffbf"], [1, "#d73027"]],
                        zmin=0, zmax=1, colorbar=dict(title="相對強弱")))
                    _fig_heat.update_layout(
                        height=max(340, 30 * len(_heat["industries"])),
                        margin=dict(l=10, r=10, t=30, b=10),
                        title="產業資金熱力圖（色階=相對指標、格內標註檔數）",
                        yaxis=dict(autorange="reversed"))
                    st.plotly_chart(_fig_heat, width="stretch")
                    _rot = industry_rotation_summary(_g)
                    st.markdown("**產業輪動讀法（狀態描述）**")
                    st.markdown("- 相對強勢產業：" + "；".join(_rot["strong"]))
                    st.markdown("- 相對弱勢產業：" + "；".join(_rot["weak"]))
                    st.dataframe(df_display(_g.round(1)), width="stretch", hide_index=True)
        except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as _e:
            st.caption(f"產業地圖暫無法產生：{_e}")
    with st.expander("🚨 異常榜單（52週新高/新低・相對量・跳空）"):
        st.caption("概念借鏡 TradingView Hotlists 公開使用方式，原創實作："
                   "只用本機快取日K，最新日非代表日（眾數日）者排除並計數；"
                   "異常僅為狀態描述、非買賣建議，催化劑請至 MOPS 查證。")
        try:
            from engines import anomaly_board as _abm
            if getattr(_abm, "LOGIC_VERSION", 0) < 126:
                import importlib; _abm = importlib.reload(_abm)
            @st.cache_data(ttl=600, show_spinner=False)
            def _ab_cached(_mtime, _logic):
                return _abm.scan_anomaly_board(_snap_path)
            _ab = _ab_cached(_db_mtime, LOGIC_VERSION)
            st.caption(f"榜單代表日 {_ab['as_of'] or '無'}｜{universe_caption(_ab)}"
                       f"｜可算 {_ab.get('computable', _ab['eligible'])} 檔｜"
                       f"{_anomaly_caption(_ab)}")
            _labels = {"new_high": "52週新高", "new_low": "52週新低",
                       "rel_volume": "相對量≥2倍", "gap_up": "跳空上漲≥3%",
                       "gap_down": "跳空下跌≤-3%"}
            render_board_tabs(st, _labels, _ab, df_display)
        except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as _e:
            st.caption(f"異常榜單暫無法產生：{_e}")
    with st.expander("🧩 型態掃描（波動收縮・口袋樞紐・量縮回檔・樞紐突破）"):
        st.caption("概念借鏡公開選股工具 VCP/Pocket Pivot 使用方式，原創實作："
                   "只用本機快取日K、條件逐項列示不合成新分數，"
                   "最新日非代表日（眾數日）者排除並計數；狀態描述、非買賣建議。")
        try:
            from engines import setup_scanner as _ss
            if getattr(_ss, "LOGIC_VERSION", 0) < 126:
                import importlib; _ss = importlib.reload(_ss)
            @st.cache_data(ttl=600, show_spinner=False)
            def _ss_cached(_mtime, _logic):
                return _ss.scan_setup_boards(_snap_path)
            _sb = _ss_cached(_db_mtime, LOGIC_VERSION)
            st.caption(f"榜單代表日 {_sb['as_of'] or '無'}｜{universe_caption(_sb)}"
                       f"｜可算 {_sb.get('computable', _sb['eligible'])} 檔｜"
                       f"{_anomaly_caption(_sb)}")
            _slabels = {"volatility_contraction": "波動收縮（距52週高≤15%・振幅比≤0.75・量縮）",
                        "pocket_pivot": "口袋樞紐（上漲量>前10日下跌最大量）",
                        "quiet_pullback": "量縮回檔（守MA60・貼MA20・量比≤0.7）",
                        "pivot_breakout": "樞紐突破（收盤>20日高・相對量≥1.5）"}
            render_board_tabs(st, _slabels, _sb, df_display)
        except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as _e:
            st.caption(f"型態掃描暫無法產生：{_e}")
    with st.expander("📈 RS 線領先榜（RS創高先行・漲跌量比・低波動百分位）"):
        st.caption("概念借鏡公開工具 RS Line／U/D Volume Ratio／歷史波動率百分位，"
                   "原創實作：RS線=個股收盤÷加權指數，基準缺失明示不可算；"
                   "HV百分位=目前HV20在近250根（含今日恰250）HV20序列百分位，為歷史波動分位非隱含波動；低波動榜附相對MA60%距離。狀態描述、非買賣建議。")
        try:
            from engines import rs_line_board as _rsb
            if getattr(_rsb, "LOGIC_VERSION", 0) < 126:
                import importlib; _rsb = importlib.reload(_rsb)
            @st.cache_data(ttl=600, show_spinner=False)
            def _rsb_cached(_mtime, _logic):
                return _rsb.scan_rs_line_boards(_snap_path)
            _rb = _rsb_cached(_db_mtime, LOGIC_VERSION)
            if not _rb["benchmark_ok"]:
                st.info("加權指數基準缺失或代表日無基準值，RS 線不可算（明示缺項）。")
            else:
                st.caption(f"榜單代表日 {_rb['as_of'] or '無'}｜{universe_caption(_rb)}"
                           f"｜可算 {_rb.get('computable', _rb['eligible'])} 檔｜"
                       f"{_anomaly_caption(_rb)}")
                _rlabels = {"rs_leading": "RS先行（RS創250日高・股價距52週高>3%）",
                            "ud_volume": "漲跌量比≥1.5且站上MA60",
                            "low_vol_percentile": "低波動百分位≤20且站上MA60"}
                render_board_tabs(st, _rlabels, _rb, df_display)
        except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as _e:
            st.caption(f"RS 線領先榜暫無法產生：{_e}")
    with st.expander("🔥 連漲連跌・乖離極端・量價背離（本機快取）"):
        st.caption("概念借鏡公開工具連續漲跌天數、乖離率與量價背離使用方式，原創實作："
                   "只用本機快取日K、條件逐項列示不合成新分數，"
                   "最新日非代表日（眾數日）者排除並計數；狀態描述、非買賣建議。")
        try:
            from engines import momentum_streak_board as _msb
            if getattr(_msb, "LOGIC_VERSION", 0) < 126:
                import importlib; _msb = importlib.reload(_msb)
            @st.cache_data(ttl=600, show_spinner=False)
            def _msb_cached(_mtime, _logic):
                return _msb.scan_momentum_streak_boards(_snap_path)
            _mb2 = _msb_cached(_db_mtime, LOGIC_VERSION)
            st.caption(f"榜單代表日 {_mb2['as_of'] or '無'}｜{universe_caption(_mb2)}"
                       f"｜可算 {_mb2.get('computable', _mb2['eligible'])} 檔｜"
                       f"{_anomaly_caption(_mb2)}")
            _mlabels = {"up_streak": "連漲≥3天", "down_streak": "連跌≥3天",
                        "deviation_extreme": "乖離MA60絕對值≥15%",
                        "price_volume_divergence": "量價背離（20日新高/新低量縮）"}
            render_board_tabs(st, _mlabels, _mb2, df_display)
        except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as _e:
            st.caption(f"連漲連跌榜暫無法產生：{_e}")
    with st.expander("🕳️ 未回補缺口・均線排列・均線糾結（本機快取）"):
        st.caption("概念借鏡公開工具跳空缺口支撐壓力、均線多空排列與均線糾結使用方式，"
                   "原創實作：近60根內寬度≥1%且未回補缺口（調整後口徑，"
                   "除權息缺口已被調整、不等於原始成交缺口）、"
                   "收盤>MA5>10>20>60>120且MA60上彎（空頭排列反之）、"
                   "MA5/10/20/60差距≤3%糾結；條件逐項列示不合成新分數，"
                   "最新日非代表日（眾數日）者排除並計數；狀態描述、非買賣建議。")
        try:
            from engines import gap_ma_board as _gmb
            if getattr(_gmb, "LOGIC_VERSION", 0) < 126:
                import importlib; _gmb = importlib.reload(_gmb)
            @st.cache_data(ttl=600, show_spinner=False)
            def _gmb_cached(_mtime, _logic):
                return _gmb.scan_gap_ma_boards(_snap_path)
            _gb = _gmb_cached(_db_mtime, LOGIC_VERSION)
            st.caption(f"榜單代表日 {_gb['as_of'] or '無'}｜{universe_caption(_gb)}"
                       f"｜可算 {_gb.get('computable', _gb['eligible'])} 檔｜"
                       f"{_anomaly_caption(_gb)}")
            _glabels = {"unfilled_gap_up": "向上未回補缺口（支撐觀察，近緣近者先）",
                        "unfilled_gap_down": "向下未回補缺口（壓力觀察，近緣近者先）",
                        "ma_bull_alignment": "均線多頭排列",
                        "ma_bear_alignment": "均線空頭排列",
                        "ma_convergence": "均線糾結（差距≤3%）"}
            render_board_tabs(st, _glabels, _gb, df_display)
        except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as _e:
            st.caption(f"未回補缺口/均線榜暫無法產生：{_e}")
    with st.expander("📊 爆量長紅長黑・連續量增（本機快取）"):
        st.caption("概念借鏡公開工具量價事件使用方式，原創實作：爆量=量比20日≥2、"
                   "長紅/長黑以實體方向篩選（實體%=收盤對開盤，≥3%/≤-3%且實體佔振幅≥60%）、"
                   "連續量增=近3日量逐日遞增且末日量比≥1.2。注意漲跌%以"
                   "前收為基準、與實體方向不同：跳空低開後拉出長紅實體者，"
                   "漲跌%仍可為負（跳空%欄位明示開盤對前收）；條件逐項列示"
                   "不合成新分數，最新日非代表日者排除並計數；狀態描述、非買賣建議。")
        try:
            from engines import volume_event_board as _veb
            if getattr(_veb, "LOGIC_VERSION", 0) < 126:
                import importlib; _veb = importlib.reload(_veb)
            @st.cache_data(ttl=600, show_spinner=False)
            def _veb_cached(_mtime, _logic):
                return _veb.scan_volume_event_boards(_snap_path)
            _vb = _veb_cached(_db_mtime, LOGIC_VERSION)
            st.caption(f"榜單代表日 {_vb['as_of'] or '無'}｜{universe_caption(_vb)}"
                       f"｜"
                       f"可算 {_vb.get('computable', _vb['eligible'])} 檔"
                       f"（排除：近2日開盤缺漏 {_vb.get('excluded_incomplete_ohlc', 0)}、"
                       f"前收/開盤無效 {_vb.get('excluded_invalid_price', 0)}、"
                       f"{_anomaly_caption(_vb)}；"
                       f"納入=可算+排除對帳）")
            _vlabels = {"volume_long_red": "爆量長紅", "volume_long_black": "爆量長黑",
                        "rising_volume_up": "連續量增上漲", "rising_volume_down": "連續量增下跌"}
            render_board_tabs(st, _vlabels, _vb, df_display)
        except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as _e:
            st.caption(f"爆量量價榜暫無法產生：{_e}")
    with st.expander("🕯️ K線型態・吞噬・長影線・十字星（本機快取）"):
        st.caption("概念借鏡公開工具K線型態使用方式，原創實作：吞噬=今日實體包覆昨日實體"
                   "且方向相反、實體≥1%；長下/上影=影線≥50%振幅、振幅≥2%、"
                   "對側影線≤25%；十字星=實體≤10%振幅、振幅≥1.5%。"
                   "附量比20日與MA20位置供驗證，條件逐項列示不合成新分數；"
                   "調整後日K口徑，型態為狀態描述、需次日確認、非買賣建議；"
                   "最新日非代表日者排除並計數。")
        try:
            from engines import candlestick_board as _csb
            if getattr(_csb, "LOGIC_VERSION", 0) < 126:
                import importlib; _csb = importlib.reload(_csb)
            @st.cache_data(ttl=600, show_spinner=False)
            def _csb_cached(_mtime, _logic):
                return _csb.scan_candlestick_boards(_snap_path)
            _cb = _csb_cached(_db_mtime, LOGIC_VERSION)
            st.caption(f"榜單代表日 {_cb['as_of'] or '無'}｜{universe_caption(_cb)}"
                       f"｜"
                       f"型態可算 {_cb.get('computable', _cb['eligible'])} 檔"
                       f"（排除：近2日OHLC不完整 {_cb.get('excluded_incomplete_ohlc', 0)}、"
                       f"高低相等無振幅 {_cb.get('excluded_flat_range', 0)}、"
                       f"前收/開盤無效 {_cb.get('excluded_invalid_price', 0)}、"
                       f"{_anomaly_caption(_cb)}；"
                       f"納入=可算+排除對帳）")
            _clabels = {"bullish_engulfing": "多頭吞噬", "bearish_engulfing": "空頭吞噬",
                        "long_lower_shadow": "長下影線（支撐觀察）",
                        "long_upper_shadow": "長上影線（壓力觀察）", "doji": "十字星"}
            render_board_tabs(st, _clabels, _cb, df_display)
        except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as _e:
            st.caption(f"K線型態榜暫無法產生：{_e}")
    with st.expander("🎯 支撐壓力距離・52週位置（本機快取）"):
        st.caption("概念借鏡公開工具支撐/壓力與52週位置使用方式，原創實作："
                   "壓力=近120根最高收盤、支撐=近120根最低收盤（皆不含今日）；"
                   "逼近壓力/支撐=距離0~3%（已突破/跌破者不入榜）；"
                   "52週位置=(收盤-近250根最低)/(最高-最低)，≥90%高位、≤10%低位，"
                   "視窗根數不足250者列實際根數明示。條件逐項列示不合成新分數；"
                   "調整後收盤口徑，狀態描述、非買賣建議，突破需量能與次日確認；"
                   "最新日非代表日者排除並計數。")
        try:
            from engines import support_resistance_board as _srb
            if getattr(_srb, "LOGIC_VERSION", 0) < 126:
                import importlib; _srb = importlib.reload(_srb)
            @st.cache_data(ttl=600, show_spinner=False)
            def _srb_cached(_mtime, _logic):
                return _srb.scan_support_resistance_boards(_snap_path)
            _sb2 = _srb_cached(_db_mtime, LOGIC_VERSION)
            st.caption(f"榜單代表日 {_sb2['as_of'] or '無'}｜{universe_caption(_sb2)}"
                       f"｜"
                       f"可算 {_sb2.get('computable', _sb2['eligible'])} 檔"
                       f"（排除：價格無效 {_sb2.get('excluded_invalid_price', 0)}、"
                       f"歷史未調整/異常列 {_sb2.get('excluded_anomaly_unadjusted', 0)} 檔"
                       f"{__import__('engines.anomaly_filter', fromlist=['x']).anomaly_tickers_label(_sb2.get('anomaly_tickers'), _sb2.get('excluded_anomaly_unadjusted', 0))}；"
                       f"單日漲跌>11%或前高/收盤>=10倍視為未調整/異常，支撐壓力失真故排除；"
                       f"納入=可算+排除對帳）")
            _srlabels = {"near_resistance": "逼近壓力（距≤3%）",
                         "near_support": "逼近支撐（距≤3%）",
                         "high_52w_position": "52週高位（≥90%）",
                         "low_52w_position": "52週低位（≤10%）"}
            render_board_tabs(st, _srlabels, _sb2, df_display)
        except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as _e:
            st.caption(f"支撐壓力榜暫無法產生：{_e}")
    with st.expander("📉 回撤修復・波動調整動能（本機快取）"):
        st.caption("概念借鏡公開工具最大回撤/修復進度/風險調整報酬使用方式，原創實作："
                   "前高=近250根最高收盤、谷底=前高後最低收盤；修復進度=(收盤-谷底)/(前高-谷底)；"
                   "波動調整動能=近60日報酬%/年化波動%（非Sharpe、不扣無風險利率）。"
                   "條件逐項列示不合成新分數；調整後收盤口徑，狀態描述、非買賣建議；"
                   "最新日非代表日者排除並計數。")
        try:
            from engines import drawdown_recovery_board as _drb
            if getattr(_drb, "LOGIC_VERSION", 0) < 126:
                import importlib; _drb = importlib.reload(_drb)
            @st.cache_data(ttl=600, show_spinner=False)
            def _drb_cached(_mtime, _logic):
                return _drb.scan_drawdown_recovery_boards(_snap_path)
            _db2 = _drb_cached(_db_mtime, LOGIC_VERSION)
            st.caption(f"榜單代表日 {_db2['as_of'] or '無'}｜{universe_caption(_db2)}"
                       f"｜"
                       f"可算 {_db2.get('computable', _db2['eligible'])} 檔"
                       f"（排除：價格無效 {_db2.get('excluded_invalid_price', 0)}、"
                       f"歷史未調整/異常列 {_db2.get('excluded_anomaly_unadjusted', 0)} 檔"
                       f"{__import__('engines.anomaly_filter', fromlist=['x']).anomaly_tickers_label(_db2.get('anomaly_tickers'), _db2.get('excluded_anomaly_unadjusted', 0))}；"
                       f"單日漲跌>11%或前高/收盤>=10倍視為未調整/異常，回撤失真故排除；"
                       f"納入=可算+排除對帳）")
            _drlabels = {"recovery_in_progress": "修復中（進度30~70%・回撤≤-10%）",
                         "near_recovery": "接近修復完成（進度≥85%）",
                         "deep_drawdown": "深回撤（距前高≤-40%）",
                         "vol_adj_momentum": "波動調整動能領先（60日報酬>0）"}
            render_board_tabs(st, _drlabels, _db2, df_display)
        except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as _e:
            st.caption(f"回撤修復榜暫無法產生：{_e}")
    with st.expander("🧭 多週期動能一致性・趨勢效率（本機快取）"):
        st.caption("概念借鏡公開工具多時間框架動能/趨勢效率比使用方式，原創實作："
                   "近5/20/60/120日報酬同向=多週期一致；短強長弱=近5日>3%但近60日<0；"
                   "趨勢效率比ER20=|20日淨變動|/20日每日|變動|總和（0~1，越高路徑越直，非預測分數）。"
                   "條件逐項列示不合成新分數；調整後收盤口徑，狀態描述、非買賣建議；"
                   "最新日非代表日者排除並計數。")
        try:
            from engines import multi_horizon_momentum_board as _mhb
            if getattr(_mhb, "LOGIC_VERSION", 0) < 126:
                import importlib; _mhb = importlib.reload(_mhb)
            @st.cache_data(ttl=600, show_spinner=False)
            def _mhb_cached(_mtime, _logic):
                return _mhb.scan_multi_horizon_boards(_snap_path)
            _mb3 = _mhb_cached(_db_mtime, LOGIC_VERSION)
            st.caption(f"榜單代表日 {_mb3['as_of'] or '無'}｜{universe_caption(_mb3)}"
                       f"｜"
                       f"可算 {_mb3.get('computable', _mb3['eligible'])} 檔"
                       f"（排除：價格無效 {_mb3.get('excluded_invalid_price', 0)}、"
                       f"{_anomaly_caption(_mb3)}；"
                       f"納入=可算+排除對帳）")
            _mhlabels = {"all_horizon_up": "全週期同向多頭（5/20/60/120日皆>0）",
                         "all_horizon_down": "全週期同向空頭（四週期皆<0）",
                         "short_strong_long_weak": "短強長弱背離（5日>3%・60日<0）",
                         "trend_efficiency": "趨勢效率領先（ER20≥0.5・20日>0）"}
            render_board_tabs(st, _mhlabels, _mb3, df_display)
        except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as _e:
            st.caption(f"多週期動能榜暫無法產生：{_e}")
    with st.expander("💧 流動性・衝擊成本（本機快取）"):
        st.caption("概念借鏡公開文獻 Amihud 非流動性指標使用方式，原創實作："
                   "Amihud20=近20日平均|日報酬|/成交值(億元)，單位為每億元，越高衝擊越大"
                   "（例：|報酬|2%÷0.1億元=0.20）；零量日不進Amihud分母與平均天數，"
                   "計算天數與零量天數分列；前40日=近20日之前40個交易日，"
                   "成交值以收盤×股數估計（調整後口徑，非官方成交值）。"
                   "條件逐項列示不合成新分數；狀態描述、非買賣建議；"
                   "最新日非代表日者排除並計數。")
        try:
            from engines import liquidity_board as _lqb
            if getattr(_lqb, "LOGIC_VERSION", 0) < 126:
                import importlib; _lqb = importlib.reload(_lqb)
            @st.cache_data(ttl=600, show_spinner=False)
            def _lqb_cached(_mtime, _logic):
                return _lqb.scan_liquidity_boards(_snap_path)
            _lb = _lqb_cached(_db_mtime, LOGIC_VERSION)
            st.caption(f"榜單代表日 {_lb['as_of'] or '無'}｜{universe_caption(_lb)}"
                       f"｜"
                       f"可算 {_lb.get('computable', _lb['eligible'])} 檔"
                       f"（排除：價格無效 {_lb.get('excluded_invalid_price', 0)}、"
                       f"{_anomaly_caption(_lb)}；"
                       f"納入=可算+排除對帳）")
            _lblabels = {"high_liquidity": "高流動性（20日均成交值估計≥5億元）",
                         "low_liquidity_amihud": "低流動性高衝擊（Amihud≥0.20/億元・均成交值<0.5億）",
                         "liquidity_improving": "流動性改善（倍數≥2・基期前40日均成交值≥0.1億）",
                         "zero_volume_risk": "零量風險（近20日零量≥3天）"}
            render_board_tabs(st, _lblabels, _lb, df_display)
        except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as _e:
            st.caption(f"流動性榜暫無法產生：{_e}")
    with st.expander("🌊 波動狀態・HV百分位・ATR（本機快取）"):
        st.caption("概念借鏡公開工具 ATR/HV 百分位與波動擴張收縮使用方式，原創實作："
                   "ATR14%=近14日真實波幅平均/收盤，ATR14%百分位=目前值在近250根ATR14%序列百分位；"
                   "HV20=近20日報酬標準差年化，HV百分位=目前HV20在近250根（含今日恰250）HV20序列百分位（視窗不足列實際根數）；"
                   "波動擴張比=HV5/HV60。低波動不代表即將突破，條件逐項列示不合成新分數；"
                   "調整後日K口徑，狀態描述、非買賣建議；最新日非代表日者排除並計數。")
        try:
            from engines import volatility_board as _vob
            if getattr(_vob, "LOGIC_VERSION", 0) < 126:
                import importlib; _vob = importlib.reload(_vob)
            @st.cache_data(ttl=600, show_spinner=False)
            def _vob_cached(_mtime, _logic):
                return _vob.scan_volatility_boards(_snap_path)
            _vo = _vob_cached(_db_mtime, LOGIC_VERSION)
            st.caption(f"榜單代表日 {_vo['as_of'] or '無'}｜{universe_caption(_vo)}"
                       f"｜可算 {_vo.get('computable', _vo['eligible'])} 檔"
                       f"（排除：價格無效 {_vo.get('excluded_invalid_price', 0)}、"
                       f"{_anomaly_caption(_vo)}；納入=可算+排除對帳）")
            _volabels = {"vol_squeeze": "波動收縮（HV百分位≤10・擴張比≤0.7）",
                         "vol_expansion": "波動擴張（HV5/HV60≥1.8）",
                         "high_atr": "高ATR（ATR14%≥5%）",
                         "vol_calm_uptrend": "低波動上升（HV百分位≤30・站上MA60・20日>0）"}
            render_board_tabs(st, _volabels, _vo, df_display)
        except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as _e:
            st.caption(f"波動榜暫無法產生：{_e}")
    with st.expander("🧾 官方榜單（借券・融資融券/券資比・外資持股比・ETF折溢價・月營收加速）"):
        st.caption("TWSE/MIS 官方公開資料原創計算；借券淨額=賣出-還券（排除調整）、"
                   "外資持股比變化需每日快照累積兩日、ETF 為預估淨值折溢價、"
                   "營收加速=年增-累計年增。狀態描述非買賣建議，缺項明示。")
        if st.button("抓取官方榜單", key="market_boards_btn"):
            try:
                from engines import market_boards as _mb
                if getattr(_mb, "LOGIC_VERSION", 0) < 126:
                    import importlib; _mb = importlib.reload(_mb)
                _boards = {}
                _boards["sbl"] = _mb.fetch_sbl_board()
                _boards["margin"] = _mb.fetch_margin_board()
                _boards["etf"] = _mb.fetch_etf_premium_board()
                _rev_names = {}
                import sqlite3 as _sq_r
                try:
                    from engines.config import DEFAULT_DB_PATH as _DBP2
                    _cr = _sq_r.connect(_DBP2)
                    try:
                        _rev_names = {str(c): n for c, n in _cr.execute(
                            "SELECT code, name FROM stock_directory "
                            "WHERE name IS NOT NULL AND name != ''")}
                    finally:
                        _cr.close()
                except (ImportError, OSError, ValueError, TypeError,
                        AttributeError, _sq_r.Error):
                    _rev_names = {}
                _boards["rev"] = _mb.fetch_revenue_acceleration_board(
                    names=_rev_names)
                try:
                    # v2.11.6：按鈕先抓取寫入快照再讀變化（舊版只讀，
                    # 雲端無排程寫入故永遠累積中 0/2）
                    from engines.snapshot_schedule import (
                        board_snapshot_changes, ensure_qfii_snapshot)
                    _boards["qfii_snapshot"] = ensure_qfii_snapshot()
                    _boards["qfii"] = board_snapshot_changes("qfii")
                except (ImportError, OSError, ValueError, TypeError, AttributeError) as _e:
                    _boards["qfii"] = {"status": "unavailable", "reason": str(_e)}
                st.session_state["market_boards"] = _boards
            except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as _e:
                st.caption(f"官方榜單暫無法產生：{_e}")
        _b = st.session_state.get("market_boards")
        if _b:
            _qf_pre = _b.get("qfii") or {}
            _qf_title = ("外資持股比變化" if _qf_pre.get("status") == "ok" else
                         f"外資持股比變化（累積中 {len(_qf_pre.get('snapshot_dates') or [])}/2日）")
            _tabs = st.tabs(["借券加空", "借券回補", "融資增加", "融資減少", "融券增加", "券資比高", _qf_title, "ETF溢價", "ETF折價", "營收加速"])
            def _show(tab, data, key, empty):
                with tab:
                    if not isinstance(data, dict) or data.get("status") not in ("ok", "accumulating"):
                        _d = data or {}
                        st.info(f"{empty}（unavailable，嘗試日期 "
                                f"{_d.get('date') or '未知'}）："
                                f"{_d.get('reason', '資料未公布或抓取失敗')}")
                    elif data.get("status") == "accumulating":
                        st.info("快照累積中：需每日快照至少兩日才計算變化，不編造。")
                    else:
                        st.caption(f"資料日/時間 {data.get('date') or data.get('as_of') or data.get('revenue_month') or ''}｜{data.get('definition','')}"
                                   + (f"｜{data['fallback_note']}" if data.get("fallback_note") else ""))
                        rows = data.get(key) or []
                        _total = (data.get("counts") or {}).get(key, len(rows))
                        st.caption(board_count_label("本榜", _total, len(rows))
                                   + "；排序取前段，截斷不代表其餘不符合。")
                        if rows:
                            import pandas as _pd
                            st.dataframe(df_display(_pd.DataFrame(rows)), width="stretch", hide_index=True)
                        else:
                            st.info(empty)
            _show(_tabs[0], _b.get("sbl"), "shorting", "借券加空榜無資料")
            _show(_tabs[1], _b.get("sbl"), "covering", "借券回補榜無資料")
            _show(_tabs[2], _b.get("margin"), "margin_increase", "融資增加榜無資料（僅上市）")
            _show(_tabs[3], _b.get("margin"), "margin_decrease", "融資減少榜無資料（僅上市）")
            _show(_tabs[4], _b.get("margin"), "short_increase", "融券增加榜無資料（僅上市）")
            _show(_tabs[5], _b.get("margin"), "short_ratio", "券資比榜無資料（僅上市）")
            _qf = _b.get("qfii") or {}
            with _tabs[6]:
                if _qf.get("status") == "ok":
                    import pandas as _pd
                    st.caption(f"{_qf.get('previous_date','')} → {_qf.get('date','')}（pp 變化，絕對值排序）")
                    st.caption(board_count_label(
                        "外資持股比變化", _qf.get("compared", len(_qf.get("rows") or [])),
                        len(_qf.get("rows") or [])))
                    if _qf.get("rows"):
                        st.dataframe(df_display(_pd.DataFrame(_qf["rows"])), width="stretch", hide_index=True)
                else:
                    _dates = _qf.get("snapshot_dates") or []
                    _counts = _qf.get("snapshot_counts") or {}
                    _snap = _b.get("qfii_snapshot") or {}
                    if _snap.get("status") == "ok":
                        st.caption(f"本次已自動寫入外資持股快照 {_snap.get('date')} "
                                   f"{_snap.get('rows', 0)} 檔，累積 "
                                   f"{_snap.get('snapshot_dates', len(_dates))}/2 日。")
                    elif _snap.get("status") in ("unavailable", "error"):
                        st.caption("本次外資持股快照抓取未成功："
                                   f"{_snap.get('detail', '來源未公布')}；下次抓取再試。")
                    _detail = "、".join(f"{d}（{_counts.get(d, '?')} 檔）" for d in _dates) or "尚無快照日"
                    st.info(f"外資持股比變化：快照累積中（已累積 {len(_dates)}/2 日：{_detail}；"
                            "符合 0 檔、顯示 0 檔，需兩日快照才計算 pp 變化），不編造。")
            _show(_tabs[7], _b.get("etf"), "premium", "ETF溢價榜無資料")
            _show(_tabs[8], _b.get("etf"), "discount", "ETF折價榜無資料")
            _show(_tabs[9], _b.get("rev"), "acceleration", "營收加速榜無資料")
    render_wantgoo_links(keys={"industry","ranking","adl","foreign_rank","major_rank","dividend_yield"})
    st.divider()
    if rank_btn:
        with st.spinner("抓取 TWSE 全市場三大法人買賣超資料中..."):
            try:
                st.session_state["rank_result"] = chip_engine.get_market_wide_institutional_ranking(top_n=rank_top_n)
                st.session_state["rank_result_top_n"] = rank_top_n
            except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as e:
                st.session_state["rank_result"] = {"status": "unavailable", "message": f"⚠️ 排行抓取失敗：{e}"}

    rank_result = st.session_state.get("rank_result")
    if rank_result and st.session_state.get("rank_result_top_n") not in (None, rank_top_n):
        st.warning("⏳ 條件已變更（每類別顯示前 N 名），下方為舊條件結果，"
                   "請按左側「🏆 抓取最新排行」重新計算，更新完成前請勿以舊數字判讀。")

    if rank_result:
        if rank_result.get("status") != "ok":
            st.warning(rank_result.get("message", "⚠️ 暫時無法取得排行資料。"))
        else:
            st.success(f"📅 資料日期：{rank_result['date']}（共 {rank_result['total_stocks']} 檔上市股票有三大法人買賣超資料）")
            st.caption("⚠️ 僅涵蓋「上市」股票，上櫃（TPEx）因資料來源不同，暫不支援此排行。資料來源：TWSE 三大法人買賣超日報 (T86)。")

            category = st.selectbox("選擇法人類別", ["三大法人合計", "外資", "投信", "自營商"])
            rankings = rank_result["rankings"][category]

            # 把「標的」（[代碼] 名稱，跟其他頁面格式一致）排到最前面顯示，
            # 原始的「代碼」「名稱」欄位保留在 DataFrame 裡（CSV 下載會完整
            # 匯出全部欄位），只是顯示順序上讓「標的」優先。
            display_cols = ["標的", "外資買賣超", "投信買賣超", "自營商買賣超", "三大法人合計買賣超"]

            def _reorder(d):
                cols = [c for c in display_cols if c in d.columns]
                rest = [c for c in d.columns if c not in cols]
                return d[cols + rest]

            buy_df = _reorder(rankings["買超前N名"])
            sell_df = _reorder(rankings["賣超前N名"])

            rk_col1, rk_col2 = st.columns(2)
            with rk_col1:
                st.markdown(f"#### 🟢 {category} 買超（顯示前 {len(buy_df)} 名／上市 {rank_result['total_stocks']} 檔母體）")
                st.dataframe(df_display(buy_df), width="stretch", hide_index=True)
                st.download_button(
                    "⬇️ 下載買超名單 (CSV)",
                    data=buy_df.to_csv(index=False).encode("utf-8-sig"),
                    file_name=f"institutional_ranking_{category}_buy_{rank_result['date']}.csv",
                    mime="text/csv",
                    key="dl_buy_csv",
                )
            with rk_col2:
                st.markdown(f"#### 🔴 {category} 賣超（顯示前 {len(sell_df)} 名／上市 {rank_result['total_stocks']} 檔母體）")
                st.dataframe(df_display(sell_df), width="stretch", hide_index=True)
                st.download_button(
                    "⬇️ 下載賣超名單 (CSV)",
                    data=sell_df.to_csv(index=False).encode("utf-8-sig"),
                    file_name=f"institutional_ranking_{category}_sell_{rank_result['date']}.csv",
                    mime="text/csv",
                    key="dl_sell_csv",
                )

            st.caption("💡 提示：連續多日出現在同一類別買超前段班的個股，依選股學院文件經驗，較具備波段上漲潛力；建議搭配「個股分析」頁面查看該股的技術面/基本面是否同步支持。")
    else:
        st.info("👈 請在左側點擊「🏆 抓取最新排行」。")
