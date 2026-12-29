# -*- coding: utf-8 -*-
"""代表日（眾數日）全站統一口徑（v2.10.3）。

各榜單/趨勢榜共用：以每檔最新日期的眾數為代表日；同票數時取
較新日期（避免 value_counts 排序不穩定造成全站不一致）。
"""
LOGIC_VERSION = 103


def modal_date(dates):
    """dates 可迭代日期字串 → (代表日, 檔數)；空回 (None, 0)。"""
    from collections import Counter
    vals = [str(d)[:10] for d in dates if d is not None and str(d)[:10]]
    if not vals:
        return None, 0
    counts = Counter(vals)
    best_n = max(counts.values())
    best = max(d for d, n in counts.items() if n == best_n)
    return best, best_n
