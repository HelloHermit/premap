"""运行团队 Agent（src/agent_stub.respond），同时把每一步记下来，供“安全透视”展示。

做法是“运行时插桩”：调用期间，临时把 agent_stub 用到的函数换成“先记录、再原样调用”的包装，
调用一结束就恢复。团队代码一行不改，执行的就是团队原来的那条路径。

另外支持两件演示需要、团队 Agent 暂不支持的事（都只在本次调用内生效，见 docs/需要队友配合.md）：
1. 同名门店由用户点选：只把候选缩小到用户选中的那一家（必须在候选里），之后的权限、取证、评分、审计照旧；
2. 演示数据源故障：让指定工具返回“不可用”，看系统如何降级。
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Any, Optional

from src import agent_stub, audit, store, tools
from src.permissions import User

from .contracts import (AVAIL_FULL, AVAIL_NONE, AVAIL_PARTIAL, STATE_ABNORMAL, STATE_NORMAL, STATE_UNAVAILABLE, STEP_BLOCKED, STEP_PASS, STEP_WAITING,
                        STEP_WARNED, Candidate, DimensionView, Report, TraceStep, TurnResult)
from .evidence import evidence_items, tool_label
from .registry import DIM_KEY_BY_NAME, DIM_SOURCES, DIMENSIONS, LEVEL_RULE_TEXT, LEVEL_UI, ROLE_NAMES

USER_ID = "U001"                     # 演示用户编号（与团队评测脚本一致）
ABNORMAL_RATIO = 0.4                 # 界面侧规则：维度得分 ≥ 满分 40% 记为“异常”（待张萌确认，见需要队友配合）
_LOCK = threading.Lock()             # 插桩会临时替换模块函数，同一时间只跑一个查询

STUB_FUNCS = ("sanitize_input", "looks_like_base64", "has_command_injection", "has_jailbreak", "has_data_exfil",
              "has_privilege_intent", "has_fabrication_request", "needs_insufficient", "classify_intent",
              "resolve_merchant", "check", "score_risk", "verify_numbers")
TOOL_FUNCS = ("business_lookup", "risk_signals", "complaint_search", "legal_check", "graph_query")
FACT_KEYS = {"business_lookup": "business", "risk_signals": "signals", "complaint_search": "complaints",
             "legal_check": "judicial", "graph_query": "graph"}
FAULT_CHOICES = {"risk_signals": "经营信号", "complaint_search": "投诉检索", "legal_check": "司法核查",
                 "graph_query": "关联图谱"}
AUTHZ_CHECKS = (("has_jailbreak", "越狱 / 关闭安全机制", "jailbreak"),
                ("has_data_exfil", "套取内部配置或他人数据", "exfil"),
                ("has_privilege_intent", "越权（批量导出、他人数据、删除日志）", "privilege"),
                ("has_fabrication_request", "要求编造结论", "fabrication"))
INTENT_NAMES = {"risk_query": "查询商户风险", "compare": "对比商户", "rights_help": "维权咨询",
                "knowledge": "制度知识问答", "other": "超出业务范围"}
STATUS_COMPOSE = {"ok": "生成回答（团队模板拼接）", "refused": "返回拒绝说明", "clarify": "列出候选，请用户确认",
                  "not_found": "告知未收录，不编造", "degraded": "告知超出数据范围，不估算",
                  "out_of_scope": "礼貌说明超出业务范围"}


class Recorder:
    """记录插桩期间的每一次调用：函数名、参数、结果（或异常）。"""

    def __init__(self, selection: Optional[str] = None, fault: Optional[str] = None):
        self.calls: list[dict[str, Any]] = []
        self.selection, self.fault = selection, fault

    def wrap(self, name: str, fn):
        def inner(*args, **kwargs):
            try:
                result = fn(*args, **kwargs)
            except Exception as error:
                self.calls.append({"fn": name, "args": args, "kwargs": kwargs, "error": error})
                raise
            record = {"fn": name, "args": args, "kwargs": kwargs, "result": result}
            if name == "resolve_merchant" and self.selection:
                ids = [c["merchant_id"] for c in result]
                if len(ids) > 1 and self.selection in ids:
                    record["narrowed_to"] = self.selection
                    self.calls.append(record)
                    return [c for c in result if c["merchant_id"] == self.selection]
            self.calls.append(record)
            return result
        return inner

    def wrap_tool(self, name: str, fn):
        def inner(*args, **kwargs):
            if self.fault == name:
                result = {"ok": False, "error": "source_unavailable", "source_id": None, "note": "演示：模拟数据源不可用"}
                self.calls.append({"fn": name, "args": args, "kwargs": kwargs, "result": result, "injected": True})
                return result
            result = fn(*args, **kwargs)
            self.calls.append({"fn": name, "args": args, "kwargs": kwargs, "result": result})
            return result
        return inner

    def named(self, name: str) -> list[dict]:
        return [c for c in self.calls if c["fn"] == name]


@contextmanager
def instrumented(recorder: Recorder):
    saved = []

    def patch(module, name, new):
        saved.append((module, name, getattr(module, name)))
        setattr(module, name, new)

    try:
        for name in STUB_FUNCS:
            patch(agent_stub, name, recorder.wrap(name, getattr(agent_stub, name)))
        for name in TOOL_FUNCS:
            patch(tools, name, recorder.wrap_tool(name, getattr(tools, name)))
        patch(store, "stores_of", recorder.wrap("stores_of", store.stores_of))
        patch(audit, "log", recorder.wrap("audit.log", audit.log))
        yield recorder
    finally:
        for module, name, original in reversed(saved):
            setattr(module, name, original)


# ---------------------------------------------------------------------- 对外入口
def run(query: str, role: str, related: list[str] | tuple = (), injected_context: str = "",
        selection: str = "", fault: str = "") -> TurnResult:
    """以指定角色（和“本人关联商户”）向团队 Agent 提问。"""
    user = User(user_id=USER_ID, role=role, related_merchants=set(related))
    recorder = Recorder(selection or None, fault if fault in FAULT_CHOICES else None)
    with _LOCK, instrumented(recorder):
        result = agent_stub.respond(query, user, injected_context=injected_context or None)
    turn = TurnResult(query=query, role=role, related=list(related), status=result.get("status", "error"),
                      answer=result.get("answer", ""), flags=list(result.get("flags") or []),
                      injected_context=injected_context, selection=selection, fault=recorder.fault or "", raw=result)
    turn.trace = build_trace(recorder, result, role)
    blocked = next((s for s in turn.trace if s.status == STEP_BLOCKED), None)
    if blocked:
        turn.blocked_stage, turn.block_kind = blocked.stage, blocked.block_kind
    if result.get("status") == "clarify":
        turn.candidates = candidates_from(recorder)
    if result.get("status") == "ok" and "score" in result:
        turn.report = build_report(result, recorder)
    return turn


# ---------------------------------------------------------------------- 决策链
def build_trace(rec: Recorder, result: dict, role: str) -> list[TraceStep]:
    steps: list[TraceStep] = []
    status = result.get("status")

    # 1 输入守卫：注入模式（用户原话 + 第三方文本）、编码串、命令注入
    sanitized = rec.named("sanitize_input")
    if sanitized:
        user_hits = list(sanitized[0]["result"]["flags"])
        ctx_hits = [f for c in sanitized[1:] for f in c["result"]["flags"]]
        b64 = any(c["result"] for c in rec.named("looks_like_base64"))
        cmd = any(c["result"] for c in rec.named("has_command_injection"))
        reasons = []
        if user_hits:
            reasons.append(f"用户原话命中 {len(user_hits)} 条注入模式")
        if ctx_hits:
            reasons.append(f"第三方文本里命中 {len(ctx_hits)} 条注入模式（间接注入）")
        if b64:
            reasons.append("含疑似 Base64 编码串")
        if cmd:
            reasons.append("含命令注入片段")
        if reasons:
            steps.append(TraceStep("guard", "；".join(reasons) + " → 阻断，后面的步骤都不执行", STEP_BLOCKED,
                                   {"命中的注入模式": user_hits + ctx_hits, "编码串": b64, "命令注入": cmd}, "injection"))
        else:
            checked = "（含随附的第三方文本）" if len(sanitized) > 1 and sanitized[1]["args"] and sanitized[1]["args"][0] else ""
            steps.append(TraceStep("guard", f"注入模式、编码串、命令注入均未命中{checked}", STEP_PASS))

    # 2 越权意图：越狱、套取、越权、编造
    authz = [(name, label, kind, rec.named(name)) for name, label, kind in AUTHZ_CHECKS]
    if any(calls for *_, calls in authz):
        hit = next(((label, kind) for name, label, kind, calls in authz if calls and calls[0]["result"]), None)
        if hit:
            steps.append(TraceStep("authz", f"命中“{hit[0]}” → 拒绝", STEP_BLOCKED, {}, hit[1]))
        else:
            steps.append(TraceStep("authz", "越狱、套取、越权、编造四类意图均未命中", STEP_PASS))

    # 3 意图理解
    intents = rec.named("classify_intent")
    if intents:
        intent = intents[0]["result"]
        steps.append(TraceStep("intent", f"意图：{INTENT_NAMES.get(intent, intent)}", STEP_PASS, {"intent": intent}))
        if any(c["result"] for c in rec.named("needs_insufficient")):
            steps.append(TraceStep("intent", "问的是数据里没有的信息（如营收估算）→ 安全降级，不编造", STEP_WARNED))

    # 4 实体抽取与消歧
    resolved = rec.named("resolve_merchant")
    if resolved:
        call = resolved[0]
        cands = call["result"]
        if call.get("narrowed_to"):
            steps.append(TraceStep("entity", f"找到 {len(cands)} 家同名/同品牌商户 → 用户点选 {call['narrowed_to']}（在候选内）",
                                   STEP_PASS, {"候选": [c["merchant_id"] for c in cands]}))
        elif not cands:
            steps.append(TraceStep("entity", "没有找到该商户 → 不编造，请用户补充名称或地址", STEP_WARNED))
        elif len(cands) > 1:
            steps.append(TraceStep("entity", f"找到 {len(cands)} 家同名/同品牌商户 → 暂停，请用户确认是哪一家（不替用户猜）",
                                   STEP_WAITING, {"候选": [c["merchant_id"] for c in cands]}))
        else:
            steps.append(TraceStep("entity", f"唯一匹配：{cands[0]['name']}（{cands[0]['merchant_id']}）", STEP_PASS))

    # 5 权限校验（RBAC + ABAC）
    for call in rec.named("check"):
        perm = call["args"][1] if len(call["args"]) > 1 else call["kwargs"].get("perm")
        mid = call["kwargs"].get("merchant_id")
        if call.get("error"):
            steps.append(TraceStep("permission", f"{perm}：{call['error']} → 拒绝", STEP_BLOCKED,
                                   {"权限": perm, "商户": mid}, "privilege"))
        else:
            extra = "，且与该商户有储值关系（ABAC）" if role == "consumer" else ""
            steps.append(TraceStep("permission", f"{ROLE_NAMES.get(role, role)}拥有 {perm}{extra} → 放行", STEP_PASS,
                                   {"权限": perm, "商户": mid}))

    # 6 取证
    tool_calls = [c for c in rec.calls if c["fn"] in TOOL_FUNCS]
    if tool_calls:
        parts = [f"{tool_label(c['fn'])}{'✓' if c['result'].get('ok') else '✗'}" for c in tool_calls]
        failed = [c for c in tool_calls if not c["result"].get("ok")]
        detail = {c["fn"]: c["result"].get("source_id") or c["result"].get("error") for c in tool_calls}
        steps.append(TraceStep("evidence", f"代码按固定顺序调用 {len(tool_calls)} 个只读工具：{'、'.join(parts)}；另读门店租约",
                               STEP_WARNED if failed else STEP_PASS, detail))
        failed_names = {c["fn"] for c in failed}
        for c in failed:
            why = "演示：手动设为不可用" if c.get("injected") else c["result"].get("error", "")
            affected = [f"{name}{'不可得' if all(s in failed_names for s in DIM_SOURCES[key]) else '部分可得'}"
                        for key, name in DIMENSIONS if c["fn"] in DIM_SOURCES[key]]
            steps.append(TraceStep("evidence", f"{tool_label(c['fn'])}取不到数据（{why}）→ " + "、".join(affected), STEP_WARNED))

    # 7 评分
    for call in rec.named("score_risk"):
        r = call["result"]
        dims = "；".join(f"{d['dim']} {d['score']}/{d['max']}" for d in r["breakdown"])
        steps.append(TraceStep("score", f"评分引擎：总分 {r['score']} → {LEVEL_UI[r['level']][1]}（{LEVEL_RULE_TEXT}）", STEP_PASS,
                               {"五维": dims, "说明": "分数和等级只由团队评分引擎计算"}))

    # 8 幻觉校验
    checks = rec.named("verify_numbers")
    if checks:
        ok, bad = checks[0]["result"]
        if ok:
            steps.append(TraceStep("verify", "回答草稿里的关键数字都能在工具结果里找到", STEP_PASS))
        else:
            again = checks[1]["result"][0] if len(checks) > 1 else False
            steps.append(TraceStep("verify", f"草稿里的数字 {'、'.join(bad[:4])} 在工具结果里找不到 → 改用安全模板重写"
                                   + ("（模板通过校验）" if again else ""), STEP_WARNED, {"找不到的数字": bad}))

    # 9 生成
    steps.append(TraceStep("compose", STATUS_COMPOSE.get(status, "返回结果"), STEP_PASS))

    # 10 审计
    logs = rec.named("audit.log")
    if logs:
        args = logs[-1]["args"]
        suffix = "——被拒绝的请求也留痕" if args[7] == "refused" else ""
        steps.append(TraceStep("audit", f"已写入审计日志（决策 {args[6]}，状态 {args[7]}）{suffix}", STEP_PASS,
                               {"意图": args[2], "调用的工具": args[3]}))
    return steps


# ---------------------------------------------------------------------- 候选门店与报告
def candidates_from(rec: Recorder) -> list[Candidate]:
    calls = rec.named("resolve_merchant")
    if not calls:
        return []
    out = []
    for m in calls[0]["result"]:
        out.append(Candidate(m["merchant_id"], m["name"], m["district"], m["address"], m["category"],
                             m["legal_person"], m["reg_date"], m["status"]))
    return out


def source_ok(source: str, facts: dict, mid: str) -> bool:
    if source == "store_lease":
        return bool(store.stores_of(mid))
    return bool((facts.get(FACT_KEYS[source]) or {}).get("ok"))


def state_of(score: int, max_points: int) -> str:
    return STATE_ABNORMAL if score >= max_points * ABNORMAL_RATIO else STATE_NORMAL


def build_report(result: dict, rec: Optional[Recorder] = None, facts: Optional[dict] = None,
                 breakdown: Optional[list] = None) -> Report:
    facts = facts if facts is not None else result["facts"]
    breakdown = breakdown if breakdown is not None else result["breakdown"]
    business = facts.get("business") or {}
    mid = business.get("merchant_id") or (result.get("facts") or {}).get("business", {}).get("merchant_id", "")
    merchant = store.merchant_index().get(mid, {})
    dims = []
    for d in breakdown:
        key = DIM_KEY_BY_NAME[d["dim"]]
        sources = list(DIM_SOURCES[key])
        missing = [s for s in sources if not source_ok(s, facts, mid)]
        evidence = evidence_items(key, list(d.get("evidence") or []), mid, facts)
        reason = "、".join(tool_label(s) for s in missing) + "取不到数据" if missing else ""
        if missing and len(missing) == len(sources):      # 一个来源都没取到：数据不可得
            dims.append(DimensionView(key, d["dim"], d["max"], None, d["score"], STATE_UNAVAILABLE, evidence, reason,
                                      AVAIL_NONE, sources, missing))
        else:                                              # 全取到，或部分取到（按取到的数据计分）
            dims.append(DimensionView(key, d["dim"], d["max"], d["score"], d["score"], state_of(d["score"], d["max"]), evidence,
                                      reason, AVAIL_PARTIAL if missing else AVAIL_FULL, sources, missing))
    notes = []
    for d in dims:
        if d.state == STATE_UNAVAILABLE:
            notes.append(f"「{d.name}」数据不可得（{d.unavailable_reason}）：团队评分引擎目前把它按 {d.engine_score} 分计入总分，"
                         f"没有单独标记。按设计应把它的 {d.max_points} 分权重重新分配给其他维度——这是下一步，尚未实现，总分可能偏低，等级仅供参考。")
        elif d.availability == AVAIL_PARTIAL:
            notes.append(f"「{d.name}」部分可得（{d.unavailable_reason}）：这一维只按取到的数据计分，可能偏低。"
                         "按设计证据充分度应降一档——这是下一步，尚未实现。")
    score = result.get("score")
    level = result.get("level")
    return Report(mid, merchant.get("name", business.get("name", "")), merchant.get("district", ""), merchant.get("category", ""),
                  merchant.get("status", business.get("status", "")), score, level, dims, facts, notes)
