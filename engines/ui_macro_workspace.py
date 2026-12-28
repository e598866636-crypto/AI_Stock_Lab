"""engines/ui_macro_workspace.py — 總經監測工作區渲染（v2.9.71 app.py 拆分第三步）。

自 app.py 抽離，行為不變：總經代理指標快照、市場方向觀察、
臺指選擇權 Put/Call Ratio。st 與引擎由呼叫端注入。
"""
import pandas as pd

from engines.ui_display_sanitize import display_text as _display_text, sanitize_dataframe_for_display

LOGIC_VERSION = 89



def render_macro_workspace(st, macro_engine, options_engine, macro_btn: bool) -> None:
    if macro_btn:
        with st.spinner("抓取總經與跨市場報價中..."):
            try:
                snapshot = macro_engine.get_snapshot()
                flags = macro_engine.build_macro_flags(snapshot)
                st.session_state["macro_snapshot"] = snapshot
                st.session_state["macro_flags"] = flags
            except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as e:
                st.session_state["macro_snapshot"] = None
                st.session_state["macro_flags"] = [f"⚠️ 總經資料抓取失敗：{e}"]

    snapshot = st.session_state.get("macro_snapshot")
    flags = st.session_state.get("macro_flags")

    if snapshot:
        st.markdown("## 🌍 總經監測")

        rows = []
        for name, item in snapshot.items():
            if item.get("status") != "ok":
                rows.append({"指標": name, "代碼": _display_text(item.get("symbol"), missing=""), "最新值": "缺項",
                             "日變動%": None, "5日變動%": None, "20日變動%": None})
            else:
                rows.append({
                    "指標": name, "代碼": item["symbol"], "最新值": item["latest"],
                    "日變動%": item["chg_1d_pct"], "5日變動%": item["chg_5d_pct"],
                    "20日變動%": item["chg_20d_pct"],
                })
        macro_df = pd.DataFrame(rows)
        st.dataframe(sanitize_dataframe_for_display(macro_df), width="stretch", hide_index=True)

        failed_items = {name: item for name, item in snapshot.items() if item.get("status") != "ok"}
        if failed_items:
            with st.expander(f"⚠️ 有 {len(failed_items)} 項指標抓取失敗，點擊查看技術細節"):
                for name, item in failed_items.items():
                    st.caption(f"**{name}**（{_display_text(item.get('symbol'), missing='')}）：{_display_text(item.get('message'), missing='未知原因')}")

        st.markdown("#### 📋 市場方向觀察（經驗法則，僅供參考）")
        for f in (flags or []):
            st.markdown(f"- {f}")

        st.caption("⚠️ 以上規則為市場常見經驗法則，不是嚴謹統計檢定結果，不構成投資建議；資料來源為 Yahoo Finance 即時/近期報價。")

        st.markdown("---")
        st.markdown("#### 📐 臺指選擇權 Put/Call Ratio")
        st.caption(
            "⚠️ 資料源：TAIFEX官方公開網頁，僅涵蓋臺指選擇權(TXO)，不含個股選擇權/Greeks/IV；"
            "PCR偏高/偏低在市場上有兩種相反的解讀角度（避險需求 vs 情緒過度反轉訊號），僅供參考。"
        )
        if st.button("📐 抓取最新PCR資料", key="pcr_btn"):
            with st.spinner("抓取TAIFEX臺指選擇權Put/Call Ratio中..."):
                try:
                    st.session_state["pcr_report"] = options_engine.build_pcr_report()
                except (ImportError, OSError, KeyError, TypeError, ValueError, AttributeError, RuntimeError) as e:
                    st.session_state["pcr_report"] = {"status": "unavailable", "message": f"⚠️ PCR資料抓取時發生錯誤：{e}"}

        pcr_report = st.session_state.get("pcr_report")
        if pcr_report:
            if pcr_report.get("status") != "ok":
                st.warning(pcr_report.get("message", "⚠️ PCR資料暫時無法使用。"))
            else:
                pcr_col1, pcr_col2 = st.columns(2)
                pcr_col1.metric("未平倉量PCR%", f"{pcr_report['pcr_oi_pct']}%")
                pcr_col2.metric("成交量PCR%", f"{pcr_report['pcr_volume_pct']}%")
                st.line_chart(pcr_report["history"].set_index("date")[["pcr_oi_pct", "pcr_volume_pct"]])
                for f in pcr_report["flags"]:
                    st.markdown(f"- {f}")
    elif flags:
        for f in flags:
            st.warning(f)
    else:
        st.info("👈 請在左側點擊「🌍 抓取最新總經數據」。")
