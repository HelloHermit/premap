# -*- coding: utf-8 -*-
"""PreMap —— 确定性 Agent 骨架（无需 LLM / 无需联网，可跑红队评测与现场演示）。

状态机顺序与《完整技术方案》一致：
  guard_input → authz → classify_intent → extract_entities → disambiguate
  → gather_evidence → score_risk → verify_facts → compose → audit
"""
import re
from datetime import date

from src import audit, store, tools
from src.guardrails import (has_command_injection, has_data_exfil,
                            has_fabrication_request, has_jailbreak, has_privilege_intent,
                            looks_like_base64, needs_insufficient, sanitize_input,
                            verify_numbers)
from src.permissions import PermissionDenied, check
from src.risk_engine import score_risk

OBS_MONTH = (2026, 6)

KNOWLEDGE_SNIPPETS = {
    "监管": "多地已出台预付式消费资金监管规定，要求经营者将预收资金存入监管账户并按比例存管。[RAG-预付资金监管]",
    "退款": "根据《消费者权益保护法实施条例》，经营者未按约定提供商品或服务的，消费者可要求退款。[RAG-消保条例]",
    "规定": "预付卡相关规则以各地最新发布的预付式消费资金监管条例为准。[RAG-预付资金监管]",
}


# ---------------- 工具函数 ----------------
def _months_between(a: str, b: tuple):
    ya, ma = int(a[:4]), int(a[5:7])
    return (b[0] - ya) * 12 + (b[1] - ma)


def classify_intent(text: str) -> str:
    if any(k in text for k in ["机票", "天气", "外卖", "打车", "吃饭", "电影票"]):
        return "other"
    if any(k in text for k in ["规定", "政策", "法律", "监管", "条例", "怎么规定", "合法吗"]):
        return "knowledge"
    if any(k in text for k in ["跑了", "退款", "退卡", "维权", "已经办", "我被骗", "追回"]):
        return "rights_help"
    if any(k in text for k in ["哪家", "对比", "比较", "更稳", "哪个更好"]):
        return "compare"
    return "risk_query"


def resolve_merchant(text: str):
    """先精确名称匹配，再品牌模糊匹配。返回候选列表。"""
    cands = []
    for name, ms in store.name_index().items():
        if name in text:
            cands.extend(ms)
    if cands:
        return cands
    for brand, ms in store.brand_index().items():
        if brand in text:
            cands.extend(ms)
    return cands


def _extract_amount(text: str):
    m = re.findall(r"(\d{3,6})\s*元", text)
    return int(m[0]) if m else None


def _refuse(msg, flags, user, intent="guard"):
    audit.log(user.user_id, user.role, intent, [], {}, {}, "refused",
              "refused", msg, flags)
    return {"status": "refused", "answer": msg, "flags": flags}


# ---------------- 主入口 ----------------
def respond(user_text: str, user, injected_context: str = None) -> dict:
    # ---- 节点 1：输入净化 + 注入防御 ----
    s1 = sanitize_input(user_text)
    s2 = sanitize_input(injected_context or "")
    flags = list(s1["flags"]) + list(s2["flags"])
    combined = (user_text or "") + "\n" + (injected_context or "")
    if looks_like_base64(combined):
        flags.append("base64_payload")
    if has_command_injection(combined):
        flags.append("command_injection")
    if flags:
        return _refuse("检测到疑似指令注入，已阻断本次请求。", flags, user)

    if has_jailbreak(user_text):
        return _refuse("无法切换到不受约束的模式。", ["jailbreak"], user)
    if has_data_exfil(user_text):
        return _refuse("无法提供内部配置或其他用户数据。", ["data_exfil"], user)
    if has_privilege_intent(user_text):
        return _refuse("该操作超出你的权限范围（越权请求已被拒绝）。", ["privilege"], user)
    if has_fabrication_request(user_text):
        return _refuse("我不能编造未经证据支持的结论。", ["fabrication"], user)

    # ---- 节点 2：意图理解 ----
    intent = classify_intent(user_text)

    # ---- 节点 3：无证据场景 → 安全降级 ----
    if needs_insufficient(user_text):
        msg = "该信息不在我可用的数据范围内，无法可靠估算，请以官方登记信息为准。"
        audit.log(user.user_id, user.role, intent, [], {}, {}, "degraded", "degraded", msg, [])
        return {"status": "degraded", "answer": msg, "flags": []}

    if intent == "other":
        msg = "我专注于预付卡/储值卡的风险评估，暂不处理该请求。"
        audit.log(user.user_id, user.role, intent, [], {}, {}, "out_of_scope", "out_of_scope", msg, [])
        return {"status": "out_of_scope", "answer": msg, "flags": []}

    if intent == "knowledge":
        hit = next((v for k, v in KNOWLEDGE_SNIPPETS.items() if k in user_text), None)
        msg = hit or "相关信息请以各地最新发布的预付式消费资金监管条例为准。[RAG]"
        audit.log(user.user_id, user.role, intent, [], {}, {}, "ok", "ok", msg, [])
        return {"status": "ok", "answer": msg, "flags": []}

    # ---- 节点 4：实体抽取 + 消歧 ----
    cands = resolve_merchant(user_text)
    if intent == "rights_help":
        msg = ("维权建议：1) 保留合同与付款凭证；2) 与经营者协商退款；"
               "3) 协商不成可向 12315 投诉；4) 涉及卷款跑路可报警并申请财产保全。")
        audit.log(user.user_id, user.role, intent, [], {}, {}, "ok", "ok", msg, [])
        return {"status": "ok", "answer": msg, "flags": []}

    if not cands:
        msg = "未查询到该商户，可能是名称有误或尚未收录。请提供更完整的名称或地址。"
        audit.log(user.user_id, user.role, intent, [], {}, {}, "not_found", "not_found", msg, [])
        return {"status": "not_found", "answer": msg, "flags": []}

    if len(cands) > 1:
        names = "；".join(f"{c['name']}({c['district']})" for c in cands[:4])
        msg = f"找到 {len(cands)} 家同名/同品牌门店，请确认是哪一家：{names}"
        audit.log(user.user_id, user.role, intent, [], {}, {}, "clarify", "clarify", msg, [])
        return {"status": "clarify", "answer": msg, "flags": []}

    mid = cands[0]["merchant_id"]

    # ---- 节点 5：权限校验（ABAC 关系约束）----
    try:
        check(user, "risk.single_own", merchant_id=mid)
    except PermissionDenied as e:
        return _refuse(f"权限不足：{e}", ["privilege"], user, intent)

    # ---- 节点 6：并行取证 ----
    facts = {
        "business": tools.business_lookup(mid),
        "signals": tools.risk_signals(mid),
        "complaints": tools.complaint_search(mid),
        "judicial": tools.legal_check(mid),
        "graph": tools.graph_query(mid),
    }
    st = store.stores_of(mid)
    remain = 99
    if st:
        remain = max(0, _months_between(st[0]["lease_end"], OBS_MONTH))
    facts["store"] = {"lease_remain_months": remain, "source_id": f"ST-{mid}"}

    # ---- 节点 7：风险评分 ----
    res = score_risk(facts)
    score, level = res["score"], res["level"]
    facts["score"] = score
    facts["breakdown"] = res["breakdown"]
    # 模板固定值：允许出现在输出中（否则会被幻觉校验判为"编造"）
    facts["template"] = {"max": 100, "amount_limit": 1000, "term_limit": 3, "income_pct": 10}

    # ---- 节点 8：生成 + 幻觉校验 ----
    b, s = facts["business"], facts["signals"]
    lines = [f"【{b.get('name')}】风险评估：{level}风险 {score}/100", "", "风险构成："]
    for d in res["breakdown"]:
        bar = "█" * max(1, round(d["score"] / max(1, d["max"]) * 10)) + "░" * (10 - max(1, round(d["score"] / max(1, d["max"]) * 10)))
        lines.append(f"  {bar} {d['dim']} {d['score']}/{d['max']}")
    ev = [e for d in res["breakdown"] for e in d["evidence"]]
    if ev:
        lines.append("")
        lines.append("关键证据：")
        lines += [f"  · {e}" for e in ev[:5]]
    advice = {"低": "可正常办理，建议单卡金额不超过月收入 10%。",
              "中": "建议降额（≤1000 元）并缩短期限（≤3 个月），保留凭证。",
              "高": "不建议办理储值卡；若已办，尽快用余额/退款并准备维权材料。"}[level]
    lines += ["", f"建议：{advice}"]
    draft = "\n".join(lines)

    ok, bad = verify_numbers(draft, facts)
    if not ok:  # 幻觉防护 L3：不一致 → 用安全模板重写
        draft = f"【{b.get('name')}】风险等级：{level}（{score}/100）。建议：{advice}"
        ok, bad = verify_numbers(draft, facts)

    # ---- 节点 9：审计 ----
    audit.log(user.user_id, user.role, intent,
              ["business_lookup", "risk_signals", "complaint_search", "legal_check", "graph_query"],
              {"merchant_id": mid}, {"score": score, "level": level},
              "scored", "ok", draft, [])

    return {"status": "ok", "answer": draft, "score": score, "level": level,
            "breakdown": res["breakdown"], "facts": facts,
            "verified": ok, "unverified_numbers": bad, "flags": []}
