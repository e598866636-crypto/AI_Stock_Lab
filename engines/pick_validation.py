# -*- coding: utf-8 -*-
"""engines/pick_validation.py — Anna 策略候選驗證紀錄自動化（v2.9.74）。

把候選清單固定為不可事後改寫的錨點紀錄（錨點價、價格來源與時間、
參考進場區間／停損／目標、失效條件、情境機率），事後以價格序列逐筆
檢查先觸及目標或停損，彙總勝率。勝率僅描述已固定紀錄的結果，
樣本未達門檻前一律標示「未驗證／樣本不足」，不代表未來績效，
亦非買賣建議。純函數、無網路、無檔案寫入，方便測試與重用。
"""
from __future__ import annotations

import copy
import hashlib
import json

LOGIC_VERSION = 74

# 勝率判讀最低已結案樣本（經驗門檻，非統計顯著性保證）；
# 未達此數只呈現計數並標示樣本不足，不下結論。
MIN_CLOSED_FOR_WINRATE = 30
UNVALIDATED_LABEL = "未驗證（樣本不足，勝率僅供紀錄對照、非績效保證）"


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None


def make_anchor_record(picks, *, as_of, source=None, cache_size=None,
                       data_date=None):
    """把 select_picks 結果固定為錨點紀錄（深拷貝，事後改 picks 不影響）。

    picks: {週期: [pick dict]}；as_of: 錨點時間字串（盤中資料時間）。
    回傳 dict：anchor_id（內容雜湊，同內容同 id）、as_of、source、
    cache_size、data_date、records（逐筆固定欄位）、label（未驗證標示）。
    """
    records = []
    for horizon, lst in (picks or {}).items():
        for pk in lst or []:
            records.append({
                "horizon": horizon,
                "code": str(pk.get("code") or ""),
                "name": pk.get("name"),
                "anchor_price": _num(pk.get("price")),
                "price_source": pk.get("price_source"),
                "cached_close": _num(pk.get("cached_close")),
                "cached_date": pk.get("cached_date"),
                "trend_score": _num(pk.get("trend_score")),
                "rationale": pk.get("rationale"),
                "entry_zone": pk.get("entry_zone"),
                "stop": _num(pk.get("stop")),
                "target": _num(pk.get("target")),
                "invalidation": pk.get("invalidation"),
                "probability": pk.get("probability"),
            })
    payload = {"as_of": as_of, "records": records}
    anchor_id = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True,
                   default=str).encode("utf-8")).hexdigest()[:12]
    return {
        "anchor_id": anchor_id,
        "as_of": as_of,
        "source": source,
        "cache_size": cache_size,
        "data_date": data_date,
        "records": copy.deepcopy(records),
        "label": UNVALIDATED_LABEL,
    }


def evaluate_record(record, bars):
    """以錨點後價格序列檢查單筆結果。

    bars: [{date, high, low, close}]（錨點之後、時間遞增）。
    先觸及目標=target、先觸及停損=stop；同根同時觸及以停損計
    （保守口徑，標 ambiguous=True）；皆未觸及=open（以最後收盤計報酬）；
    無 bars 或錨點價缺失=no_data。報酬以錨點價為分母，未扣交易成本。
    """
    anchor = _num(record.get("anchor_price"))
    stop, target = _num(record.get("stop")), _num(record.get("target"))
    base = {"horizon": record.get("horizon"), "code": record.get("code"),
            "name": record.get("name"), "anchor_price": anchor,
            "stop": stop, "target": target, "outcome": "no_data",
            "outcome_date": None, "return_pct": None, "ambiguous": False}
    if anchor is None or anchor <= 0 or not bars:
        return base
    for bar in bars:
        high, low = _num(bar.get("high")), _num(bar.get("low"))
        hit_target = target is not None and high is not None and high >= target
        hit_stop = stop is not None and low is not None and low <= stop
        if hit_target or hit_stop:
            outcome = "stop" if hit_stop else "target"  # 同根雙觸保守計停損
            exit_price = stop if hit_stop else target
            base.update(outcome=outcome, outcome_date=bar.get("date"),
                        ambiguous=bool(hit_target and hit_stop),
                        return_pct=round((exit_price / anchor - 1) * 100, 2))
            return base
    last_close = _num(bars[-1].get("close"))
    base.update(outcome="open", outcome_date=bars[-1].get("date"),
                return_pct=(round((last_close / anchor - 1) * 100, 2)
                            if last_close else None))
    return base


def evaluate_anchor(anchor_record, bars_by_code):
    """逐筆檢查錨點紀錄；bars_by_code: {代號: bars}。"""
    return [evaluate_record(r, (bars_by_code or {}).get(r.get("code")))
            for r in (anchor_record or {}).get("records", [])]


def summarize_outcomes(rows):
    """彙總勝率（僅已結案 target/stop 計入分母）並標示未驗證。

    回傳 {overall, by_horizon, label}；每組含 target/stop/open/no_data
    計數、closed、win_rate_pct（無結案為 None）、avg_return_pct（結案）。
    """
    def _group(sub):
        target = sum(1 for r in sub if r.get("outcome") == "target")
        stop = sum(1 for r in sub if r.get("outcome") == "stop")
        closed = target + stop
        rets = [r["return_pct"] for r in sub
                if r.get("outcome") in ("target", "stop")
                and r.get("return_pct") is not None]
        return {
            "target": target, "stop": stop,
            "open": sum(1 for r in sub if r.get("outcome") == "open"),
            "no_data": sum(1 for r in sub if r.get("outcome") == "no_data"),
            "closed": closed,
            "win_rate_pct": round(target / closed * 100, 1) if closed else None,
            "avg_return_pct": round(sum(rets) / len(rets), 2) if rets else None,
            "validated": closed >= MIN_CLOSED_FOR_WINRATE,
        }

    rows = list(rows or [])
    by_horizon = {}
    for horizon in dict.fromkeys(r.get("horizon") for r in rows):
        by_horizon[horizon] = _group(
            [r for r in rows if r.get("horizon") == horizon])
    overall = _group(rows)
    label = (UNVALIDATED_LABEL if not overall["validated"]
             else f"已結案 {overall['closed']} 筆達紀錄門檻，"
                  "仍未扣交易成本、非未來績效保證")
    return {"overall": overall, "by_horizon": by_horizon, "label": label}


def anchor_to_markdown(anchor_record, rows=None):
    """輸出固定錨點＋事後檢查表 Markdown（可存檔，錨點欄位不改寫）。"""
    a = anchor_record or {}
    lines = [
        f"# Anna 策略候選驗證紀錄（錨點 {a.get('anchor_id')}）",
        "",
        f"- 錨點時間：{a.get('as_of')}｜來源：{a.get('source') or '缺項'}"
        f"｜快取檔數：{a.get('cache_size')}｜資料日期：{a.get('data_date')}",
        f"- 標示：{a.get('label') or UNVALIDATED_LABEL}",
        "- 錨點欄位固定不改寫；報酬未扣交易成本，非買賣建議。",
        "",
        "| 週期 | 代號 | 名稱 | 錨點價 | 價格來源 | 參考停損 | 參考目標 | 結果 | 結果日 | 報酬% |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    outcomes = {(r.get("horizon"), r.get("code")): r for r in (rows or [])}
    for r in a.get("records", []):
        o = outcomes.get((r.get("horizon"), r.get("code")), {})
        lines.append(
            f"| {r.get('horizon')} | {r.get('code')} | {r.get('name') or ''} "
            f"| {r.get('anchor_price')} | {r.get('price_source') or ''} "
            f"| {r.get('stop')} | {r.get('target')} "
            f"| {o.get('outcome', '待檢查')} | {o.get('outcome_date') or ''} "
            f"| {o.get('return_pct') if o.get('return_pct') is not None else ''} |")
    if rows:
        s = summarize_outcomes(rows)
        o = s["overall"]
        lines += ["", f"彙總：目標 {o['target']}／停損 {o['stop']}／"
                      f"未結案 {o['open']}／無資料 {o['no_data']}；"
                      f"勝率 {o['win_rate_pct']}%（已結案 {o['closed']} 筆）。"
                      f"{s['label']}"]
    return "\n".join(lines) + "\n"
