# -*- coding: utf-8 -*-
"""自選清單與每日筆記渲染（v2.9.82 儀表板吸收）。

沿用 watchlist_status（狀態機）＋ daily_notes 表，本機 DB 保存。
Streamlit Cloud 檔案系統不持久：重啟/重新部署後自選與筆記可能遺失，
畫面明示並提供 JSON 下載備份。儀表板自選（實查 1 檔 2464 盟立）與
筆記（0 筆）不自動匯入，使用者在此自行新增/編輯/刪除。
"""
import json
from datetime import date

LOGIC_VERSION = 82
CLOUD_WARNING = ("⚠️ 自選與筆記保存在本機資料庫（data/tqai.db）；Streamlit Cloud "
                 "檔案系統不持久，雲端重啟/重新部署後可能遺失。請定期下載下方"
                 "JSON 備份，重要筆記另存一份。")


def render_watchlist_notes(st, *, df_display) -> None:
    from engines.dashboard_overview import directory_map
    from engines.db_engine import DatabaseEngine

    st.markdown("### ⭐ 自選清單與每日筆記（儀表板吸收）")
    st.warning(CLOUD_WARNING)
    directory = directory_map()
    wl = DatabaseEngine.list_watchlist()
    query = st.text_input("搜尋自選（代號/名稱/備註）", key="wl_search",
                          placeholder="例：2464 或 盟立")
    rows = []
    for r in (wl.to_dict("records") if not wl.empty else []):
        code = str(r.get("ticker") or "")
        name = (directory.get(code) or {}).get("name") or ""
        row = {"代號": code, "名稱": name or "缺項（名錄查無）",
               "狀態": r.get("status"), "備註": r.get("note") or "",
               "更新時間": r.get("updated_at")}
        if query.strip() and query.strip() not in f"{code} {name} {row['備註']}":
            continue
        rows.append(row)
    if rows:
        st.dataframe(df_display(rows), width="stretch", hide_index=True)
    elif wl.empty:
        st.info("自選清單目前 0 檔（明示缺項，不靜默消失）；用下方表單新增，"
                "例如儀表板自選 2464 盟立需在此手動加入，程式不自動匯入儀表板資料。")
    else:
        st.info(f"搜尋「{query}」無符合自選（共 {len(wl)} 檔）。")

    st.markdown("#### 新增/編輯自選")
    c1, c2 = st.columns(2)
    code_in = c1.text_input("股票代號", key="wl_code", placeholder="例：2464")
    states = list(DatabaseEngine.WATCHLIST_STATES)
    status_in = c2.selectbox("狀態", states, key="wl_status")
    note_in = st.text_input("備註", key="wl_note")
    b1, b2 = st.columns(2)
    if b1.button("新增/更新自選", key="wl_save", use_container_width=True):
        if not code_in.strip():
            st.error("請先輸入股票代號。")
        else:
            res = DatabaseEngine.set_watchlist_status(
                code_in.strip().upper(), status_in, note=note_in or None)
            (st.success if res.get("status") == "ok" else st.error)(
                f"已儲存 {code_in.strip().upper()}（{status_in}）"
                if res.get("status") == "ok" else res.get("message"))
            if res.get("status") == "ok":
                st.rerun()
    existing = [str(t) for t in (wl["ticker"].tolist() if not wl.empty else [])]
    if existing:
        target = st.selectbox("刪除自選（選代號）", existing, key="wl_delete_target")
        if b2.button("刪除所選自選", key="wl_delete", use_container_width=True):
            res = DatabaseEngine.delete_watchlist_status(target)
            (st.success if res.get("status") == "ok" else st.error)(
                f"已刪除 {target}（歷史紀錄保留）"
                if res.get("status") == "ok" else res.get("message"))
            if res.get("status") == "ok":
                st.rerun()

    st.markdown("#### 📝 每日筆記")
    note_day = st.date_input("筆記日期", value=date.today(), key="daily_note_date")
    existing_note = DatabaseEngine.get_daily_note(note_day.isoformat())
    content = st.text_area(
        "筆記內容", value=(existing_note or {}).get("content") or "",
        key=f"daily_note_content_{note_day.isoformat()}",
        placeholder="例：盤後重點、明日觀察、風險提醒…")
    if existing_note:
        st.caption(f"該日已有筆記，最後更新 {existing_note.get('updated_at')}；儲存將覆寫。")
    n1, n2 = st.columns(2)
    if n1.button("儲存每日筆記", key="daily_note_save", use_container_width=True):
        res = DatabaseEngine.upsert_daily_note(note_day.isoformat(), content)
        (st.success if res.get("status") == "ok" else st.error)(
            f"已儲存 {note_day.isoformat()} 筆記"
            if res.get("status") == "ok" else res.get("message"))
        if res.get("status") == "ok":
            st.rerun()
    if existing_note and n2.button("刪除該日筆記", key="daily_note_delete",
                                   use_container_width=True):
        res = DatabaseEngine.delete_daily_note(note_day.isoformat())
        (st.success if res.get("status") == "ok" else st.error)(
            f"已刪除 {note_day.isoformat()} 筆記"
            if res.get("status") == "ok" else res.get("message"))
        if res.get("status") == "ok":
            st.rerun()
    notes = DatabaseEngine.list_daily_notes(limit=10)
    if notes.empty:
        st.info("每日筆記目前 0 筆（明示缺項）；儲存後在此列出近 10 筆。")
    else:
        st.dataframe(df_display(
            [{"日期": r["note_date"], "內容": r["content"],
              "更新時間": r["updated_at"]} for r in notes.to_dict("records")]),
            width="stretch", hide_index=True)
    backup = DatabaseEngine.export_watchlist_notes()
    st.download_button(
        "⬇️ 下載自選＋筆記備份（JSON）",
        data=json.dumps(backup, ensure_ascii=False, indent=2),
        file_name=f"tqai_watchlist_notes_{date.today().isoformat()}.json",
        mime="application/json", key="wl_notes_backup")
    st.caption(f"備份含自選 {len(backup['watchlist'])} 檔、每日筆記 "
               f"{len(backup['daily_notes'])} 筆（匯出時間 {backup['exported_at']}）。")
