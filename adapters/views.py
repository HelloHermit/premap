"""界面里团队 Agent 不直接提供的几个视图。每个视图都先过团队的 permissions.check，再调用团队函数。

- 商户自查（risk.self_view）：团队 Agent 的查询入口只认 risk.single_own，商户角色会被拒；
  这里按团队权限 risk.self_view 放行后，用团队的 5 个工具 + 评分引擎算本店分数，并写审计。
- 证据回溯（rights.generate，敏感操作）：团队权限表里有这项权限，但团队 Agent 没用上；这里先过 rights.generate，
  再按团队 risk.single_own 的储值关系约束（消费者只能查有储值关系的店），用团队工具调出完整证据链，写审计。
- 辖区总览（risk.aggregate）、导出（data.export）、审计日志（audit.read）、规则配置（rule.config）。
取证方式与团队 Agent 第 6 步完全一致（同样的工具、同样的门店租约算法），测试会核对分数相同。
"""

from __future__ import annotations

import csv
import io
from datetime import datetime
from functools import lru_cache

from src import agent_stub, audit, config, permissions, store, tools
from src.permissions import PermissionDenied, User
from src.risk_engine import score_risk

from . import team_agent
from .contracts import STEP_BLOCKED, STEP_PASS, Backtrack, TraceStep, TurnResult
from .evidence import records_for, table_of, tool_label
from .team_agent import FACT_KEYS, USER_ID, build_report, source_ok
from .registry import EVIDENCE_LAYERS, LEVEL_UI, ROLE_NAMES, can_see_full_profile

TOOL_SEQUENCE = ["business_lookup", "risk_signals", "complaint_search", "legal_check", "graph_query"]


def gather_facts(mid: str) -> dict:
    """与团队 Agent 第 6 步相同：5 个只读工具 + 门店租约剩余月数（沿用团队的算法）。"""
    facts = {"business": tools.business_lookup(mid), "signals": tools.risk_signals(mid),
             "complaints": tools.complaint_search(mid), "judicial": tools.legal_check(mid),
             "graph": tools.graph_query(mid)}
    stores = store.stores_of(mid)
    remain = max(0, agent_stub._months_between(stores[0]["lease_end"], agent_stub.OBS_MONTH)) if stores else 99
    facts["store"] = {"lease_remain_months": remain, "source_id": f"ST-{mid}"}
    return facts


def allowed(role: str, perm: str, related=(), merchant_id: str | None = None) -> tuple[bool, str]:
    try:
        permissions.check(User(USER_ID, role, set(related)), perm, merchant_id=merchant_id)
        return True, ""
    except PermissionDenied as error:
        return False, str(error)


def self_view(role: str, related: list[str], merchant_id: str) -> TurnResult:
    """商户自查：先过团队权限 risk.self_view，再用团队工具和评分引擎算本店分数。"""
    query = "本店自查"
    ok, why = allowed(role, "risk.self_view", related, merchant_id)
    turn = TurnResult(query=query, role=role, related=list(related), status="", answer="", source="ui_view")
    if not ok:
        turn.status, turn.answer = "refused", f"权限不足：{why}"
        turn.trace = [TraceStep("permission", f"risk.self_view：{why} → 拒绝", STEP_BLOCKED, {}, "privilege")]
        turn.blocked_stage, turn.block_kind = "permission", "privilege"
        audit.log(USER_ID, role, "self_view", [], {"merchant_id": merchant_id}, {}, "refused", "refused", turn.answer, ["privilege"])
        return turn
    facts = gather_facts(merchant_id)
    result = score_risk(facts)
    name = facts["business"].get("name", merchant_id)
    turn.status = "ok"
    turn.answer = f"【{name}】本店风险评估：{result['level']}风险 {result['score']}/100（团队评分引擎）。"
    turn.raw = {"status": "ok", "score": result["score"], "level": result["level"], "breakdown": result["breakdown"]}
    turn.report = build_report({"score": result["score"], "level": result["level"]}, facts=facts, breakdown=result["breakdown"])
    audit.log(USER_ID, role, "self_view", TOOL_SEQUENCE, {"merchant_id": merchant_id},
              {"score": result["score"], "level": result["level"]}, "scored", "ok", turn.answer, [])
    turn.trace = [
        TraceStep("permission", f"{ROLE_NAMES.get(role, role)}拥有 risk.self_view，且只查本主体 {merchant_id} → 放行", STEP_PASS),
        TraceStep("evidence", "按团队 Agent 相同顺序调用 5 个只读工具；另读门店租约", STEP_PASS),
        TraceStep("score", f"评分引擎：总分 {result['score']} → {LEVEL_UI[result['level']][1]}", STEP_PASS),
        TraceStep("compose", "生成本店评分说明（界面组合团队函数：团队 Agent 暂不支持商户自查）", STEP_PASS),
        TraceStep("audit", "已写入审计日志（意图 self_view）", STEP_PASS),
    ]
    return turn


@lru_cache(maxsize=1)
def _all_scores() -> tuple:
    rows = []
    for m in store.merchants():
        facts = gather_facts(m["merchant_id"])
        r = score_risk(facts)
        rows.append((m["merchant_id"], m["name"], m["district"], m["category"], m["status"], r["score"], r["level"],
                     tuple((d["dim"], d["score"], d["max"]) for d in r["breakdown"])))
    return tuple(rows)


def overview(role: str, log: bool = True) -> list[dict]:
    """辖区总览：需要 risk.aggregate。只用代码批量评分，不调用大模型。"""
    ok, why = allowed(role, "risk.aggregate")
    if not ok:
        raise PermissionDenied(why)
    rows = [{"商户编号": mid, "名称": name, "所在区": district, "业态": category, "工商状态": status, "总分": score,
             "等级": LEVEL_UI[level][1], **{dim: s for dim, s, _ in dims}}
            for mid, name, district, category, status, score, level, dims in _all_scores()]
    if log:
        audit.log(USER_ID, role, "aggregate", TOOL_SEQUENCE, {"merchants": len(rows)}, {}, "aggregate", "ok",
                  f"辖区总览 {len(rows)} 家", [])
    return rows


def export_csv(role: str, rows: list[dict]) -> bytes:
    """导出：需要 data.export。导出的是评分汇总，不含任何联系方式。"""
    ok, why = allowed(role, "data.export")
    if not ok:
        raise PermissionDenied(why)
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0].keys()) if rows else ["商户编号"])
    writer.writeheader()
    writer.writerows(rows)
    audit.log(USER_ID, role, "export", [], {"rows": len(rows)}, {}, "export", "ok", f"导出 {len(rows)} 行", [])
    return ("﻿" + buffer.getvalue()).encode("utf-8")


def audit_rows(role: str, limit: int = 50) -> list[dict]:
    ok, why = allowed(role, "audit.read")
    if not ok:
        raise PermissionDenied(why)
    return [{"时间": r[0], "用户": r[1], "角色": r[2], "意图": r[3], "状态": r[4], "决策": r[5], "拦截标记": r[6]}
            for r in audit.recent(limit)]


def rule_config(role: str) -> dict:
    ok, why = allowed(role, "rule.config")
    if not ok:
        raise PermissionDenied(why)
    return {"weights": dict(config.WEIGHTS), "thresholds": list(config.LEVEL_THRESHOLDS),
            "tools": list(tools.TOOL_WHITELIST), "role_perms": {r: sorted(p) for r, p in permissions.ROLE_PERMS.items()},
            "forbidden": sorted(permissions.FORBIDDEN_ALWAYS), "sensitive": sorted(config.SENSITIVE_PERMS)}


def related_from_cards(user_id: str = USER_ID) -> list[str]:
    """演示用户在储值卡表里有卡的商户（团队数据 prepaid_cards.csv）。"""
    return sorted({c["merchant_id"] for c in store.prepaid_cards() if c["user_id"] == user_id})


# ---------------------------------------------------------------- 证据回溯
RIGHTS_QUERY = "我去年办的卡那家店跑了，怎么维权？"   # 与赵涌红队用例 BN-004 同一句：团队 Agent 走“维权”意图


def _lines(tool: str, mid: str, facts: dict) -> list[str]:
    """把团队工具的结果写成几句人话（只用工具返回的字段，不另外推断）。"""
    r = facts.get(FACT_KEYS.get(tool, "store")) or {}
    if tool == "business_lookup":
        return [f"登记状态：{r['status']}", f"成立日期：{r['reg_date']}；注册资本：{r['reg_capital']} 万元",
                f"近 12 个月变更 {r['change_count_12m']} 次（最近一次 {r['last_change_date']}）"]
    if tool == "legal_check":
        kinds = "、".join(f"{k} {v} 条" for k, v in (r.get("by_type") or {}).items())
        return [f"涉诉 / 执行记录 {r['total']} 条" + (f"：{kinds}" if kinds else ""), f"其中作为被告 {r['as_defendant']} 条"]
    if tool == "store_lease":
        return [f"{x['store_name']}：租约 {x['lease_start']} 至 {x['lease_end']}" for x in store.stores_of(mid)]
    if tool == "risk_signals":
        return [f"{r['window']}：社保人数 {r['employees_ss_first']} → {r['employees_ss_last']}；"
                f"月投诉 {r['complaints_first']} → {r['complaints_last']}；评分 {r['rating_first']} → {r['rating_last']}",
                f"法人变更 {r['legal_person_changed_cnt']} 次；租赁纠纷 {r['rent_dispute_cnt']} 次"]
    if tool == "complaint_search":
        kinds = "、".join(f"{k} {v}" for k, v in (r.get("by_category") or {}).items())
        return [f"投诉 {r['total']} 条" + (f"：{kinds}" if kinds else ""), f"“卷款跑路”类占比 {r.get('runaway_ratio', 0):.0%}"]
    if tool == "graph_query":
        return [f"关联风险 {r['risk_score_0_1']}（0–1，按两跳内关联方传导；团队工具列出的关联方 {len(r.get('related') or [])} 个，最多列 6 个）"] \
            + list(r.get("evidence") or [])
    return []


def chain_layers(mid: str, facts: dict, full: bool) -> list[dict]:
    """按层整理证据链。每项：工具、来源编号、几句话、记录编号；有“查看完整证据”权限的角色另带原始记录。"""
    layers = []
    for layer, desc, tool_names in EVIDENCE_LAYERS:
        items = []
        for tool in tool_names:
            ok = source_ok(tool, facts, mid)
            result = facts.get(FACT_KEYS.get(tool, "store")) or {}       # 门店租约不是白名单工具，在 facts["store"]
            source_id = result.get("source_id", "")
            text = "；".join(result.get("evidence") or []) if tool == "graph_query" else ""
            record_ids, records = records_for(tool, mid, facts, text) if ok else ([], [])
            items.append({"tool": tool, "label": tool_label(tool), "table": table_of(tool), "source_id": source_id if ok else "",
                          "ok": ok, "lines": _lines(tool, mid, facts) if ok else ["取不到（数据源不可用）"],
                          "record_ids": record_ids, "records": records if full else []})
        layers.append({"layer": layer, "desc": desc, "items": items})
    return layers


def evidence_chain(role: str, related: list[str], merchant_id: str, confirmed: bool, fault: str = "") -> Backtrack:
    """证据回溯：团队权限 rights.generate（敏感操作：要二次确认、写审计）＋储值关系约束，再用团队工具调证据。"""
    result = Backtrack(role=role, merchant_id=merchant_id, ok=False, full_profile=can_see_full_profile(role),
                       generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"))
    for perm, mid in (("rights.generate", None), ("risk.single_own", merchant_id)):
        ok, why = allowed(role, perm, related, mid)
        if not ok:
            result.reason = f"权限不足：{why}"
            audit.log(USER_ID, role, "rights_backtrack", [], {"merchant_id": merchant_id}, {}, "refused", "refused",
                      result.reason, ["privilege"])
            return result
    if not confirmed:
        result.reason = "这是敏感操作（团队配置 SENSITIVE_PERMS），请先勾选“只用于本人维权，不外传”"
        return result
    facts = gather_facts(merchant_id)
    if fault:
        facts[FACT_KEYS[fault]] = {"ok": False, "error": "source_unavailable"}
    scored = score_risk(facts)
    result.report = build_report({"score": scored["score"], "level": scored["level"]}, facts=facts, breakdown=scored["breakdown"])
    result.layers = chain_layers(merchant_id, facts, result.full_profile)
    result.cards = [c for c in store.prepaid_cards() if c["user_id"] == USER_ID and c["merchant_id"] == merchant_id]
    advice = team_agent.run(RIGHTS_QUERY, role, related)
    result.team_advice = advice.answer if advice.status == "ok" else ""
    result.ok = True
    audit.log(USER_ID, role, "rights_backtrack", TOOL_SEQUENCE, {"merchant_id": merchant_id},
              {"score": scored["score"], "level": scored["level"]}, "backtrack", "ok", f"证据回溯 {merchant_id}", [])
    return result
