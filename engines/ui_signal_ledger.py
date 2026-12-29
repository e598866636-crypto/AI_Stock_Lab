# -*- coding: utf-8 -*-
"""訊號追蹤帳本 UI 呈現（v2.9.93）：凍結訊號、5/20日對帳狀態。"""
LOGIC_VERSION = 94


def render_signal_ledger(st, *, df_display):
    from engines.signal_ledger import ledger_summary, load_ledger, reconcile
    st.markdown("#### 📒 訊號追蹤帳本（凍結／對帳）")
    st.caption("每日自動凍結（趨勢強度≥70∩60日正報酬）存檔不覆寫，5/20 個交易日後以收盤對帳；"
               "未滿天數標待對帳，不估計。累積真實樣本外證據用。")
    if st.button("🔁 立即對帳（5/20日）", key="signal_ledger_reconcile"):
        try:
            res = reconcile()
            st.success(f"對帳更新 {res['updated']} 筆；總 {res['total']} 筆，"
                       f"5日已對帳 {res['reconciled_5d']}、20日 {res['reconciled_20d']}。")
        except (ImportError, OSError, KeyError, TypeError, ValueError, RuntimeError) as e:
            st.warning(f"對帳暫無法執行：{e}")
    try:
        rows = load_ledger(limit=200)
        summary = ledger_summary(rows)
    except (ImportError, OSError, KeyError, TypeError, ValueError, RuntimeError) as e:
        st.warning(f"帳本讀取失敗：{e}")
        return
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("凍結訊號", summary["total"])
    c2.metric("訊號日數", summary["signal_days"])
    c3.metric("5日已對帳", summary["ret_5d"]["n"])
    c4.metric("20日已對帳", summary["ret_20d"]["n"])
    st.caption(f"最新訊號日 {summary['latest_signal_date'] or '無'}｜"
               f"5日平均 {summary['ret_5d']['avg_ret_pct']}%／勝率 {summary['ret_5d']['win_rate_pct']}%｜"
               f"20日平均 {summary['ret_20d']['avg_ret_pct']}%／勝率 {summary['ret_20d']['win_rate_pct']}%｜"
               f"{summary['label']}")
    if not rows:
        st.info("帳本目前 0 筆（明示缺項）；程式自動更新達應有收盤日後每日自動凍結多方交集訊號。")
    else:
        st.dataframe(df_display([{
            "訊號日": r["signal_date"], "代號": r["code"], "訊號": r["signal_name"],
            "分數": r["score"], "凍結收盤": r["close_price"],
            "5日報酬%": (round(r["ret_5d"] * 100, 2) if r["ret_5d"] is not None else "待對帳"),
            "20日報酬%": (round(r["ret_20d"] * 100, 2) if r["ret_20d"] is not None else "待對帳"),
        } for r in rows]), width="stretch", hide_index=True)
