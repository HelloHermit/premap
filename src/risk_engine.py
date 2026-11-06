# -*- coding: utf-8 -*-
"""风险评分引擎：确定性规则，五维加权，输出可解释分解。仅标准库。"""
from src.config import WEIGHTS, level_of


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def score_risk(facts: dict) -> dict:
    b = facts.get("business", {}) or {}
    s = facts.get("signals", {}) or {}
    c = facts.get("complaints", {}) or {}
    j = facts.get("judicial", {}) or {}
    g = facts.get("graph", {}) or {}

    # ① 经营稳定性 (25)
    ev1 = []
    drop = _clamp(float(s.get("employees_ss_drop_pct", 0)), 0, 1)
    p1 = drop * 15
    if drop > 0.15:
        ev1.append(f"社保人数由 {s.get('employees_ss_first')} 降至 {s.get('employees_ss_last')} [{s.get('source_id')}]")
    chg = int(b.get("change_count_12m", 0) or 0)
    p1 += _clamp(chg, 0, 3) / 3 * 6
    if chg >= 2:
        ev1.append(f"12 个月内法人变更 {chg} 次 [{b.get('source_id')}]")
    age_bonus = 4 if str(b.get("reg_date", "9999"))[:4] >= "2024" else 0
    p1 += age_bonus
    d1 = _clamp(round(p1), 0, WEIGHTS["business_stability"])

    # ② 投诉信号 (25)
    ev2 = []
    recent, early = c.get("recent_cnt", 0), max(1, c.get("early_cnt", 1))
    growth = _clamp((recent - early) / early, 0, 3)
    p2 = growth / 3 * 15
    if recent > early:
        ev2.append(f"投诉 {early}→{recent}，环比上升 [{c.get('source_id')}]")
    p2 += _clamp(float(c.get("runaway_ratio", 0)) * 40, 0, 10)
    if c.get("runaway_ratio", 0) > 0:
        ev2.append(f"'卷款跑路'类投诉占比 {c.get('runaway_ratio')} [{c.get('source_id')}]")
    d2 = _clamp(round(p2), 0, WEIGHTS["complaint_signal"])

    # ③ 司法风险 (20)
    ev3 = []
    total_j = int(j.get("total", 0) or 0)
    p3 = _clamp(total_j * 6, 0, 14)
    if total_j:
        ev3.append(f"涉诉/执行记录 {total_j} 条 [{j.get('source_id')}]")
    severe = sum(v for k, v in (j.get("by_type") or {}).items() if k in ("失信被执行", "限制高消费"))
    p3 += _clamp(severe * 4, 0, 6)
    if severe:
        ev3.append(f"其中失信/限高 {severe} 条")
    d3 = _clamp(round(p3), 0, WEIGHTS["judicial_risk"])

    # ④ 图谱关联风险 (15)
    d4 = _clamp(round(float(g.get("risk_score_0_1", 0)) * WEIGHTS["graph_risk"]), 0, WEIGHTS["graph_risk"])
    ev4 = list(g.get("evidence") or [])

    # ⑤ 门店经营面 (15)
    ev5 = []
    rem = float(facts.get("store", {}).get("lease_remain_months", 99) or 99)
    p5 = _clamp((12 - rem) / 12 * 8, 0, 8) if rem < 12 else 0
    if rem < 6:
        ev5.append(f"门店租约剩余约 {rem} 个月 [{facts.get('store', {}).get('source_id')}]")
    rate_drop = _clamp(float(s.get("rating_first", 5)) - float(s.get("rating_last", 5)), 0, 3)
    p5 += _clamp(rate_drop * 3, 0, 7)
    if rate_drop > 0.5:
        ev5.append(f"评分由 {s.get('rating_first')} 降至 {s.get('rating_last')} [{s.get('source_id')}]")
    d5 = _clamp(round(p5), 0, WEIGHTS["store_health"])

    score = int(_clamp(d1 + d2 + d3 + d4 + d5, 0, 100))
    breakdown = [
        {"dim": "经营稳定性", "score": d1, "max": WEIGHTS["business_stability"], "evidence": ev1},
        {"dim": "投诉信号", "score": d2, "max": WEIGHTS["complaint_signal"], "evidence": ev2},
        {"dim": "司法风险", "score": d3, "max": WEIGHTS["judicial_risk"], "evidence": ev3},
        {"dim": "图谱关联", "score": d4, "max": WEIGHTS["graph_risk"], "evidence": ev4},
        {"dim": "门店经营面", "score": d5, "max": WEIGHTS["store_health"], "evidence": ev5},
    ]
    return {"score": score, "level": level_of(score), "breakdown": breakdown}
