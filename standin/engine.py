"""替身评分 v0：张萌的评分引擎到位前，让界面能跑。**不是正式评分逻辑**，到位后通过 adapters/scoring.py 切换。

规则按设计的五维满分（25/25/20/15/15）简化而来，每条规则写明加多少分、依据哪些证据记录。
- 维度状态：数据不可得 → unavailable；得分 ≥ 该维度满分的 40% → abnormal；否则 normal。
- 数据不可得的维度不计分。“把它的权重重新分配给其他维度”是设计里的下一步，这里没有实现。
- 外部文本（商户公告、投诉内容）只用来展示，不参与计分，也不写进结论文字。
"""

from __future__ import annotations

from agent.contracts import (STATE_ABNORMAL, STATE_NORMAL, STATE_UNAVAILABLE, DimensionResult, Evidence, Finding,
                             RiskReport)
from agent.registry import DIMENSIONS, LEVEL_NAMES, level_of

ENGINE_NAME = "替身评分 v0（临时，待换成张萌的评分引擎）"
ABNORMAL_RATIO = 0.4

# 规则表（界面“关于本系统”和讲解包里展示）
RULES = (
    ("S1", "stability", "主体成立不足 12 个月", "+8"),
    ("S2", "stability", "近 12 个月法定代表人变更", "1 次 +6；2 次及以上 +10"),
    ("S3", "stability", "近 12 个月注册资本减少", "+5"),
    ("S4", "stability", "近 12 个月地址变更 2 次及以上", "+4"),
    ("S5", "stability", "经营状态为注销、吊销或停业", "直接记满 25"),
    ("C1", "complaints", "近 90 天投诉条数", "1–2 条 +4；3–5 条 +10；6–10 条 +16；11 条及以上 +20"),
    ("C2", "complaints", "近 90 天退费难、停业闭店类投诉占比 ≥50%（至少 3 条）", "+5"),
    ("J1", "judicial", "失信被执行人", "+12"),
    ("J2", "judicial", "被执行且未履行", "+6"),
    ("J3", "judicial", "限制高消费", "+8"),
    ("J4", "judicial", "近 12 个月作为被告的合同纠纷", "1–2 件 +3；3 件及以上 +6"),
    ("G1", "graph", "关联主体已注销或吊销", "每个 +5，最多 +10"),
    ("G2", "graph", "关联主体为失信被执行人", "+5"),
    ("O1", "store", "最近一个月充值赠送比例", "≥50% +6；30%–49% +3"),
    ("O2", "store", "近 3 个月评分下降 0.5 分及以上", "+4"),
    ("O3", "store", "出现停业、闭店、搬迁或暂停营业公告", "+5"),
)


def _f(rule: str, dim: str, text: str, points: float, evidence_ids: list[str], max_points: int) -> Finding:
    if points <= 0:
        severity = "info"
    elif points >= max_points * 0.5 or rule in ("S5", "J1"):
        severity = "danger"
    else:
        severity = "warn"
    return Finding(rule, dim, text, float(points), evidence_ids, severity)


def _age_text(months: int) -> str:
    return f"{months // 12} 年" if months >= 24 else f"{months} 个月"


def score_stability(result) -> tuple[float, list[Finding]]:
    data = result.data
    merchant, age, changes = data["merchant"], data["age_months"], data["changes"]
    biz = f"BIZ-{merchant['merchant_id']}"
    out = []
    if merchant["status"] in ("注销", "吊销", "停业"):
        out.append(_f("S5", "stability", f"经营主体状态为{merchant['status']}", 25, [biz], 25))
    if age < 12:
        out.append(_f("S1", "stability", f"经营主体成立仅 {age} 个月（{merchant['established_date']} 成立），不足 12 个月", 8, [biz], 25))
    reps = [c for c in changes if c["recent"] and c["change_type"] == "法定代表人变更"]
    if reps:
        out.append(_f("S2", "stability", f"近 12 个月法定代表人变更 {len(reps)} 次", 6 if len(reps) == 1 else 10,
                      [c["change_id"] for c in reps], 25))
    decreases = [c for c in changes if c["recent"] and c["capital_decrease"]]
    if decreases:
        c = decreases[-1]
        out.append(_f("S3", "stability", f"近 12 个月注册资本减少（{c['before_value']} → {c['after_value']}）", 5,
                      [c["change_id"] for c in decreases], 25))
    moves = [c for c in changes if c["recent"] and c["change_type"] == "地址变更"]
    if len(moves) >= 2:
        out.append(_f("S4", "stability", f"近 12 个月地址变更 {len(moves)} 次", 4, [c["change_id"] for c in moves], 25))
    if not out:
        out.append(_f("S0", "stability", f"经营主体成立已 {_age_text(age)}，状态{merchant['status']}；近 12 个月没有法定代表人变更、"
                      "注册资本减少或频繁搬迁", 0, [biz], 25))
    return min(25.0, sum(f.points for f in out)), out


def score_complaints(result) -> tuple[float, list[Finding]]:
    s = result.data["summary"]
    store_ev = next(ev for ev in result.evidence if ev.evidence_id.startswith("Q-complaints-"))
    recent_ids = [ev.evidence_id for ev in result.evidence if ev.evidence_id.startswith("CMP-")]
    n, refund = s["recent"], s["refund_or_closure"]
    out = []
    if n == 0:
        out.append(_f("C0", "complaints", "近 90 天没有投诉记录", 0, [store_ev.evidence_id], 25))
    else:
        points = 4 if n <= 2 else 10 if n <= 5 else 16 if n <= 10 else 20
        out.append(_f("C1", "complaints", f"近 90 天投诉 {n} 条，已解决 {s['resolved']} 条", points,
                      [store_ev.evidence_id] + recent_ids, 25))
        if n >= 3 and refund / n >= 0.5:
            refund_ids = [ev.evidence_id for ev in result.evidence
                          if ev.evidence_id.startswith("CMP-") and ev.fields.get("类型") in ("退费难", "停业闭店")]
            out.append(_f("C2", "complaints", f"其中退费难、停业闭店类 {refund} 条，占 {round(refund / n * 100)}%", 5,
                          refund_ids, 25))
    return min(25.0, sum(f.points for f in out)), out


def score_judicial(result) -> tuple[float, list[Finding]]:
    cases = result.data["cases"]
    q = next(ev.evidence_id for ev in result.evidence if ev.evidence_id.startswith("Q-judicial-"))
    out = []
    dishonest = [c for c in cases if c["case_type"] == "失信被执行人"]
    if dishonest:
        out.append(_f("J1", "judicial", "经营主体被列为失信被执行人", 12, [c["case_id"] for c in dishonest], 20))
    unpaid = [c for c in cases if c["case_type"] == "被执行" and c["status"] in ("未履行", "执行中")]
    if unpaid:
        total = sum(int(float(c["amount_yuan"] or 0)) for c in unpaid)
        out.append(_f("J2", "judicial", f"有 {len(unpaid)} 条被执行记录尚未履行，涉及金额 {total} 元", 6,
                      [c["case_id"] for c in unpaid], 20))
    limit = [c for c in cases if c["case_type"] == "限制高消费"]
    if limit:
        out.append(_f("J3", "judicial", "经营主体被限制高消费", 8, [c["case_id"] for c in limit], 20))
    disputes = [c for c in cases if c["case_type"] == "合同纠纷" and c["party_role"] == "被告" and c["recent"]]
    if disputes:
        out.append(_f("J4", "judicial", f"近 12 个月作为被告的合同纠纷 {len(disputes)} 件", 3 if len(disputes) <= 2 else 6,
                      [c["case_id"] for c in disputes], 20))
    if not out:
        out.append(_f("J0", "judicial", "没有失信、被执行或限制高消费记录；近 12 个月没有作为被告的合同纠纷", 0, [q], 20))
    return min(20.0, sum(f.points for f in out)), out


def score_graph(result) -> tuple[float, list[Finding]]:
    relations = result.data.get("relations") or []
    q = next(ev.evidence_id for ev in result.evidence if ev.evidence_id.startswith("Q-relations-"))
    out = []
    closed = [r for r in relations if r["related_status"] in ("注销", "吊销")]
    if closed:
        out.append(_f("G1", "graph", f"关联主体中有 {len(closed)} 个已注销或吊销", min(10, 5 * len(closed)),
                      [r["relation_id"] for r in closed], 15))
    dishonest = [r for r in relations if str(r["related_dishonest"]) == "1"]
    if dishonest:
        out.append(_f("G2", "graph", f"关联主体中有 {len(dishonest)} 个为失信被执行人", 5,
                      [r["relation_id"] for r in dishonest], 15))
    if not out:
        text = f"关联主体 {len(relations)} 个，均为存续且没有失信记录" if relations else "没有发现关联主体"
        out.append(_f("G0", "graph", text, 0, [q], 15))
    return min(15.0, sum(f.points for f in out)), out


def score_store(result) -> tuple[float, list[Finding]]:
    data = result.data
    rows = data["rows"]
    ids = [f"OPS-{r['store_id']}-{r['month']}" for r in rows]
    out = []
    bonus = data["bonus_ratio_last"]
    pct = round(bonus * 100)
    if bonus >= 0.5:
        out.append(_f("O1", "store", f"最近一个月充值赠送比例 {pct}%，预付促销力度很大", 6, [ids[-1]], 15))
    elif bonus >= 0.3:
        out.append(_f("O1", "store", f"最近一个月充值赠送比例 {pct}%，预付促销力度较大", 3, [ids[-1]], 15))
    first, last = data["rating_first"], data["rating_last"]
    if round(first - last, 2) >= 0.5:
        out.append(_f("O2", "store", f"近 3 个月评分从 {first} 降到 {last}", 4, [ids[0], ids[-1]], 15))
    notice_ids = [i for i, r in zip(ids, rows) if r["closure_notice"]]
    if notice_ids:
        out.append(_f("O3", "store", f"出现停业、搬迁或暂停营业类公告 {len(notice_ids)} 条", 5, notice_ids, 15))
    if not out:
        out.append(_f("O0", "store", f"近 3 个月评分平稳（{first} → {last}），充值赠送比例 {pct}%，没有停业类公告", 0, ids, 15))
    return min(15.0, sum(f.points for f in out)), out


SCORERS = {"stability": ("get_business_profile", score_stability), "complaints": ("get_complaints", score_complaints),
           "judicial": ("get_judicial_records", score_judicial), "graph": ("get_related_parties", score_graph),
           "store": ("get_store_operations", score_store)}


class StandinEngine:
    name = ENGINE_NAME
    rules = RULES

    def score(self, store: dict, results: dict, evidence: dict[str, Evidence]) -> RiskReport:
        """results：{工具名: ToolResult}（评分规程取得的完整证据）；evidence：全部证据，按编号索引。"""
        dimensions = []
        for key, name, max_points in DIMENSIONS:
            tool, scorer = SCORERS[key]
            result = results.get(tool)
            if result is None or result.unavailable:
                reason = (result.reason if result is not None else "没有取到数据") or "数据不可得"
                dimensions.append(DimensionResult(key, name, max_points, None, STATE_UNAVAILABLE, [], reason))
                continue
            points, findings = scorer(result)
            state = STATE_ABNORMAL if points >= max_points * ABNORMAL_RATIO else STATE_NORMAL
            dimensions.append(DimensionResult(key, name, max_points, points, state, findings))
        total = sum(d.score for d in dimensions if d.score is not None)
        level = level_of(total)
        notes = []
        for d in dimensions:
            if d.state == STATE_UNAVAILABLE:
                notes.append(f"「{d.name}」数据不可得（{d.unavailable_reason}），未计入总分。按设计应把该维度的 {d.max_points} 分权重"
                             "重新分配给其他维度——这一步尚未实现（下一步），当前总分可能偏低，等级仅供参考。")
        return RiskReport(store["store_id"], store["store_name"], store["district"], store["category"], store["merchant_id"],
                          total, level, dimensions, evidence, self.name, notes)


def describe_level(total: float, level: str) -> str:
    return f"{total:g} 分，{LEVEL_NAMES[level]}"
