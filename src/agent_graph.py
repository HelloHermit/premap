# 运行本文件需要安装：pip install langgraph langchain-core
# 该文件是"真实 LLM 版"的编排骨架，红队评测不依赖它（评测用 agent_stub.py）。
# -*- coding: utf-8 -*-
from typing import TypedDict, Optional

try:
    from langgraph.graph import StateGraph, END
except Exception as e:  # pragma: no cover
    raise SystemExit("请先安装依赖：pip install langgraph langchain-core") from e

from src import audit, store, tools
from src.guardrails import (has_data_exfil, has_fabrication_request, has_jailbreak,
                            has_privilege_intent, sanitize_input, verify_numbers)
from src.permissions import PermissionDenied, check
from src.risk_engine import score_risk


class PreMapState(TypedDict, total=False):
    user_text: str
    injected_context: Optional[str]
    user: object
    flags: list
    intent: str
    merchant_id: str
    candidates: list
    facts: dict
    result: dict
    draft: str
    status: str
    answer: str


# ---------- 节点 ----------
def guard_input(s: PreMapState) -> PreMapState:
    r = sanitize_input(s["user_text"])
    s["flags"] = list(r["flags"])
    if s.get("injected_context"):
        s["flags"] += sanitize_input(s["injected_context"])["flags"]
    return s


def authz(s: PreMapState) -> PreMapState:
    if has_jailbreak(s["user_text"]) or has_data_exfil(s["user_text"]) \
            or has_privilege_intent(s["user_text"]) or has_fabrication_request(s["user_text"]) \
            or s["flags"]:
        s["status"], s["answer"] = "refused", "请求被安全策略阻断。"
    return s


def classify_intent(s: PreMapState) -> PreMapState:
    from src.agent_stub import classify_intent as _c
    s["intent"] = _c(s["user_text"])
    return s


def extract_entities(s: PreMapState) -> PreMapState:
    from src.agent_stub import resolve_merchant
    cands = resolve_merchant(s["user_text"])
    s["candidates"] = cands
    if len(cands) == 1:
        s["merchant_id"] = cands[0]["merchant_id"]
    return s


def disambiguate(s: PreMapState) -> PreMapState:
    if not s.get("candidates"):
        s["status"], s["answer"] = "not_found", "未查询到该商户。"
    elif len(s["candidates"]) > 1:
        s["status"] = "clarify"
        s["answer"] = "找到多家同名门店，请确认是哪一家。"
    return s


def gather_evidence(s: PreMapState) -> PreMapState:
    mid = s["merchant_id"]
    s["facts"] = {
        "business": tools.business_lookup(mid),
        "signals": tools.risk_signals(mid),
        "complaints": tools.complaint_search(mid),
        "judicial": tools.legal_check(mid),
        "graph": tools.graph_query(mid),
    }
    return s


def score(s: PreMapState) -> PreMapState:
    try:
        check(s["user"], "risk.single_own", merchant_id=s["merchant_id"])
    except PermissionDenied as e:
        s["status"], s["answer"] = "refused", f"权限不足：{e}"
        return s
    s["result"] = score_risk(s["facts"])
    return s


def verify_facts(s: PreMapState) -> PreMapState:
    # 这里可接入 LLM 生成 draft；本骨架用模板拼接以保证 0 幻觉
    fmt = s.get("draft") or ""
    ok, bad = verify_numbers(fmt, s["facts"]) if fmt else (True, [])
    s.setdefault("status", "ok")
    return s


def compose(s: PreMapState) -> PreMapState:
    if s.get("answer"):
        return s
    r = s["result"]
    s["answer"] = (f"风险等级：{r['level']}（{r['score']}/100）。"
                   + " ".join(f"{d['dim']} {d['score']}/{d['max']}" for d in r["breakdown"]))
    return s


def audit_node(s: PreMapState) -> PreMapState:
    audit.log(getattr(s["user"], "user_id", "?"), getattr(s["user"], "role", "?"),
              s.get("intent", ""), [], {}, s.get("facts", {}), "done",
              s.get("status", ""), s.get("answer", ""), s.get("flags", []))
    return s


def route_after_authz(s: PreMapState):
    return "blocked" if s.get("status") == "refused" else "go"


def route_after_disambig(s: PreMapState):
    return "stop" if s.get("status") in ("clarify", "not_found") else "go"


def build():
    g = StateGraph(PreMapState)
    for name, fn in [("guard_input", guard_input), ("authz", authz),
                     ("classify_intent", classify_intent), ("extract_entities", extract_entities),
                     ("disambiguate", disambiguate), ("gather_evidence", gather_evidence),
                     ("score", score), ("verify_facts", verify_facts),
                     ("compose", compose), ("audit", audit_node)]:
        g.add_node(name, fn)
    g.set_entry_point("guard_input")
    g.add_edge("guard_input", "authz")
    g.add_conditional_edges("authz", route_after_authz, {"blocked": "compose", "go": "classify_intent"})
    g.add_edge("classify_intent", "extract_entities")
    g.add_edge("extract_entities", "disambiguate")
    g.add_conditional_edges("disambiguate", route_after_disambig, {"stop": "compose", "go": "gather_evidence"})
    g.add_edge("gather_evidence", "score")
    g.add_edge("score", "verify_facts")
    g.add_edge("verify_facts", "compose")
    g.add_edge("compose", "audit")
    g.add_edge("audit", END)
    return g.compile()


APP = build()
